/*
 * ESP32 syringe-pump firmware: protocol v2 safety control.
 *
 * GPIO mapping is deliberately retained: pump 1 STEP/DIR 25/27, pump 2
 * STEP/DIR 17/14, and the CNC-shield shared active-low enable on GPIO 15.
 * The ±190 mm software coordinate is a nominal, unverified commissioning
 * boundary; it is not a substitute for verified mechanical limits/endstops.
 */

#include <Arduino.h>
#include <WiFi.h>
#include <AsyncTCP.h>
#include <ESPAsyncWebServer.h>
#include <LittleFS.h>
#include <AccelStepper.h>
#include <ArduinoOTA.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <esp_system.h>

#include <atomic>

#include "control_safety.h"

#if __has_include("wifi_secrets.h")
#include "wifi_secrets.h"
#endif
#ifndef WIFI_STA_SSID
#define WIFI_STA_SSID ""
#endif
#ifndef WIFI_STA_PASSWORD
#define WIFI_STA_PASSWORD ""
#endif
#ifndef WIFI_AP_SSID
#define WIFI_AP_SSID "Pump-Setup"
#endif
#ifndef WIFI_AP_PASSWORD
#define WIFI_AP_PASSWORD "configure"
#endif

#ifndef OTA_HOSTNAME
#define OTA_HOSTNAME "ESP32-Stepper"
#endif
#ifndef OTA_PASSWORD
#define OTA_PASSWORD "CHANGE_ME_OTA_PASSWORD"
#endif

using namespace control_safety;

// Preserve the confirmed CNC Shield wiring. EN is physically shared.
constexpr uint8_t X_EN_PIN = 15;
constexpr uint8_t X_STEP_PIN = 17;
constexpr uint8_t X_DIR_PIN = 14;
constexpr uint8_t Z_EN_PIN = 15;
constexpr uint8_t Z_STEP_PIN = 25;
constexpr uint8_t Z_DIR_PIN = 27;

constexpr int kStepsPerRev = 200;
constexpr int kMicrostepping = 16;
constexpr float kLeadScrewLeadMm = 4.0f;
constexpr float kMaxSpeed = kMaxMotorSpeed;
constexpr float kNormalAcceleration = 3200.0f;
constexpr float kJogAcceleration = 10000.0f;
constexpr long kTravelMin = -kNominalTravelLimitSteps;
constexpr long kTravelMax = kNominalTravelLimitSteps;
constexpr uint32_t kMaxWebSocketPayload = 512;
constexpr uint8_t kCommandQueueLength = 12;
constexpr uint8_t kConnectionQueueLength = 12;
constexpr uint8_t kMaxTrackedClients = 12;
constexpr uint32_t kStateMovingIntervalMs = 250;
constexpr uint32_t kStateIdleIntervalMs = 1000;
constexpr uint32_t kStaAttemptWindowMs = 10000;
constexpr uint32_t kStaRetryMinimumMs = 5000;
constexpr uint32_t kStaRetryMaximumMs = 60000;

struct Syringe {
  const char* id;
  float sizeMl;
  float diameterMm;
};

// Nominal geometry only; empirical calibration requires safe-bench measurement.
const Syringe kSyringes[] = {
    {"BD_1mL", 1.0f, 4.78f},       {"BD_3mL", 3.0f, 8.66f},
    {"BD_5mL", 5.0f, 12.06f},      {"BD_10mL", 10.0f, 14.5f},
    {"BD_20mL", 20.0f, 19.13f},    {"BD_30mL", 30.0f, 21.7f},
    {"BD_60mL", 60.0f, 26.7f},     {"Omnifix_1mL", 1.0f, 4.7f},
    {"Omnifix_3mL", 3.0f, 9.7f},   {"Omnifix_5mL", 5.0f, 12.5f},
    {"Omnifix_10mL", 10.0f, 15.9f},{"Omnifix_20mL", 20.0f, 20.1f},
    {"Omnifix_30mL", 30.0f, 22.6f},{"Omnifix_60mL", 60.0f, 29.0f},
};
constexpr size_t kSyringeCount = sizeof(kSyringes) / sizeof(kSyringes[0]);

enum class CommandType : uint8_t {
  kGetState, kClaim, kRelease, kHeartbeat, kSetZero, kManualJog,
  kManualKeepalive, kManualStop, kSetCalibration, kDualInfuse,
};
enum class ConnectionType : uint8_t { kConnect, kDisconnect };
enum class WiFiDiagnosticType : uint8_t { kStaDisconnected };

struct ControlCommand {
  CommandType type;
  uint32_t clientId;
  uint32_t commandId;
  uint32_t bootId;
  uint32_t lease;
  uint32_t jogId;
  uint32_t receivedAt;
  uint8_t pump;
  bool senderOnAp;
  JogDirection direction;
  float speed;
  float factor;
  float totalVolume;
  float flowRate;
  int ratio1;
  int ratio2;
  char syringe[20];
  char syringe1[20];
  char syringe2[20];
};

struct ConnectionEvent {
  ConnectionType type;
  uint32_t clientId;
  bool onAp;
};

struct StopMetadata {
  uint32_t clientId;
  uint32_t commandId;
};

struct WiFiDiagnostic {
  WiFiDiagnosticType type;
  uint16_t reason;
};

struct ClientSlot {
  uint32_t id = 0;
  bool onAp = false;
  bool pendingConnectState = false;
  uint32_t lastCommandId = 0;
};

struct RunParameters {
  char syringe1[20] = "";
  char syringe2[20] = "";
  float totalVolume = 0.0f;
  float flowRate = 0.0f;
  int ratio1 = 0;
  int ratio2 = 0;
  uint32_t nominalDurationMs = 0;
  uint32_t elapsedMs = 0;
  uint32_t startedAt = 0;
  bool pump1Active = false;
  bool pump2Active = false;
};

AsyncWebServer server(80);
AsyncWebSocket ws("/ws");
AccelStepper stepper1(AccelStepper::DRIVER, Z_STEP_PIN, Z_DIR_PIN);
AccelStepper stepper2(AccelStepper::DRIVER, X_STEP_PIN, X_DIR_PIN);
Preferences preferences;

QueueHandle_t commandQueue = nullptr;
QueueHandle_t connectionQueue = nullptr;
QueueHandle_t stopMetadataQueue = nullptr;
QueueHandle_t wifiDiagnosticQueue = nullptr;
// The safety-stop bit is deliberately independent from reply metadata.  A
// conditional disconnect cannot overwrite an unconditional stop request.
std::atomic<bool> stopAllPending{false};
std::atomic<bool> connectionQueueOverflow{false};
std::atomic<uint32_t> wifiDiagnosticDrops{0};
bool controlReady = false;
Lease controllerLease;
uint32_t bootId = 0;
uint32_t stateVersion = 1;
uint32_t nextLeaseToken = 1;
ClientSlot clients[kMaxTrackedClients];
float calibrations1[kSyringeCount];
float calibrations2[kSyringeCount];
bool preferencesReady = false;
bool zeroed1 = false;
bool zeroed2 = false;
bool manualJogActive1 = false;
bool manualJogActive2 = false;
uint32_t jogId1 = 0;
uint32_t jogId2 = 0;
uint32_t jogExpires1 = 0;
uint32_t jogExpires2 = 0;
bool dualInfusionActive = false;
bool runComplete = false;
bool motorLocked = true;
bool controllerOnAp = false;
bool accessPointActive = false;
bool otaEnabled = false;
bool otaUpdating = false;
bool webServerStarted = false;
bool staAttemptInProgress = false;
bool staConnectedLogged = false;
bool staDisabledLogged = false;
bool staDeferredForApController = false;
bool otaDecisionLogged = false;
uint32_t staAttemptStartedAt = 0;
uint32_t nextStaAttemptAt = 0;
uint32_t staBackoffMs = kStaRetryMinimumMs;
long softwarePosition1 = 0;
long softwarePosition2 = 0;
char stopReason[48] = "";
RunParameters lastRun;

void sendStateTo(uint32_t clientId, uint32_t commandId = 0,
                 int accepted = -1, const char* error = nullptr);
void broadcastState();
void stopAllMotion(const char* reason);
void configureWebServer();
void setupWiFi();
void serviceWiFi(uint32_t now);
void setupOTAIfPossible();
void deferStaRetriesForApController();
void resumeStaRetriesAfterApController();

const Syringe* findSyringe(const char* id, size_t* index = nullptr) {
  if (id == nullptr) return nullptr;
  for (size_t i = 0; i < kSyringeCount; ++i) {
    if (strcmp(id, kSyringes[i].id) == 0) {
      if (index != nullptr) *index = i;
      return &kSyringes[i];
    }
  }
  return nullptr;
}

float stepsPerMl(const Syringe& syringe, float factor) {
  const float theoretical = (4000.0f * kStepsPerRev * kMicrostepping) /
                            (PI * syringe.diameterMm * syringe.diameterMm *
                             kLeadScrewLeadMm);
  return theoretical * factor;
}

void copyText(char* destination, size_t capacity, const char* source) {
  if (capacity == 0) return;
  if (source == nullptr) {
    destination[0] = '\0';
    return;
  }
  size_t i = 0;
  for (; i + 1 < capacity && source[i] != '\0'; ++i) destination[i] = source[i];
  destination[i] = '\0';
}

void setStopReason(const char* reason) {
  copyText(stopReason, sizeof(stopReason), reason);
}

void touchState() {
  ++stateVersion;
  if (stateVersion == 0) ++stateVersion;
}

bool isIdle() {
  return !dualInfusionActive && !manualJogActive1 && !manualJogActive2;
}

const char* currentStatus() {
  if (dualInfusionActive) return "dual_infusing";
  if (manualJogActive1 || manualJogActive2) return "jogging";
  return runComplete ? "complete" : "stopped";
}

uint32_t runElapsedMs(uint32_t now) {
  return dualInfusionActive ? now - lastRun.startedAt : lastRun.elapsedMs;
}

void restoreNormalMotion(AccelStepper& stepper) {
  stepper.setAcceleration(kNormalAcceleration);
  stepper.setMaxSpeed(kMaxSpeed);
}

// Must run only from loop().  Resetting current position after stop() cancels
// any old target rather than allowing it to resume under a later command.
void cancelStepper(AccelStepper& stepper) {
  stepper.stop();
  stepper.setCurrentPosition(stepper.currentPosition());
  restoreNormalMotion(stepper);
}

void lockMotor() {
  digitalWrite(X_EN_PIN, LOW);  // shared EN15; active low
  motorLocked = true;
}

void unlockMotor() {
  // The prior shield commissioning did not verify safe electrical release.
  // Preserve holding torque instead of changing EN behavior speculatively.
  digitalWrite(X_EN_PIN, LOW);
  motorLocked = true;
}

void clearController() {
  const bool releasingApController = controllerOnAp;
  controllerLease = Lease{};
  controllerOnAp = false;
  if (releasingApController) resumeStaRetriesAfterApController();
}

void stopAllMotion(const char* reason) {
  const uint32_t now = millis();
  if (dualInfusionActive) lastRun.elapsedMs = now - lastRun.startedAt;
  cancelStepper(stepper1);
  cancelStepper(stepper2);
  softwarePosition1 = stepper1.currentPosition();
  softwarePosition2 = stepper2.currentPosition();
  manualJogActive1 = false;
  manualJogActive2 = false;
  jogId1 = 0;
  jogId2 = 0;
  jogExpires1 = 0;
  jogExpires2 = 0;
  dualInfusionActive = false;
  runComplete = false;
  setStopReason(reason);
  unlockMotor();
  touchState();
}

void stopSingleJog(uint8_t pump, const char* reason) {
  if (pump == 1) {
    cancelStepper(stepper1);
    softwarePosition1 = stepper1.currentPosition();
    manualJogActive1 = false;
    jogId1 = 0;
    jogExpires1 = 0;
  } else {
    cancelStepper(stepper2);
    softwarePosition2 = stepper2.currentPosition();
    manualJogActive2 = false;
    jogId2 = 0;
    jogExpires2 = 0;
  }
  runComplete = false;
  setStopReason(reason);
  touchState();
}

ClientSlot* clientSlot(uint32_t id, bool create) {
  ClientSlot* freeSlot = nullptr;
  for (uint8_t i = 0; i < kMaxTrackedClients; ++i) {
    if (clients[i].id == id) return &clients[i];
    if (clients[i].id == 0 && freeSlot == nullptr) freeSlot = &clients[i];
  }
  if (create && freeSlot != nullptr) {
    *freeSlot = ClientSlot{};
    freeSlot->id = id;
    return freeSlot;
  }
  return nullptr;
}

void forgetClient(uint32_t id) {
  ClientSlot* slot = clientSlot(id, false);
  if (slot != nullptr) *slot = ClientSlot{};
}

bool clientStillConnected(uint32_t clientId) {
  AsyncWebSocketClient* client = ws.client(clientId);
  return client != nullptr && client->status() == WS_CONNECTED;
}

bool clientLooksLikeApPeer(AsyncWebSocketClient* client) {
  if (client == nullptr) return false;
  const IPAddress ap = WiFi.softAPIP();
  const IPAddress peer = client->remoteIP();
  return ap != IPAddress(0, 0, 0, 0) && peer[0] == ap[0] &&
         peer[1] == ap[1] && peer[2] == ap[2];
}

bool copyJsonString(JsonVariantConst value, char* output, size_t capacity) {
  if (value.isNull() || value.is<bool>() || !value.is<const char*>()) return false;
  const char* text = value.as<const char*>();
  if (text == nullptr || strlen(text) >= capacity) return false;
  copyText(output, capacity, text);
  return true;
}

bool readFiniteNumber(JsonVariantConst value, double& output) {
  if (value.isNull() || value.is<bool>() || value.is<const char*>() ||
      value.is<JsonArray>() || value.is<JsonObject>()) return false;
  output = value.as<double>();
  return std::isfinite(output);
}

bool readUint32(JsonVariantConst value, uint32_t& output, bool nonzero = true) {
  double number = 0.0;
  if (!readFiniteNumber(value, number) || number < 0.0 ||
      number > static_cast<double>(UINT32_MAX) || floor(number) != number ||
      (nonzero && number == 0.0)) return false;
  output = static_cast<uint32_t>(number);
  return true;
}

bool readIntRange(JsonVariantConst value, int minimum, int maximum, int& output) {
  double number = 0.0;
  if (!readFiniteNumber(value, number) || floor(number) != number ||
      number < minimum || number > maximum) return false;
  output = static_cast<int>(number);
  return true;
}

bool readFloatRange(JsonVariantConst value, float minimum, float maximum,
                    float& output) {
  double number = 0.0;
  if (!readFiniteNumber(value, number) || !finiteInRange(number, minimum, maximum)) {
    return false;
  }
  output = static_cast<float>(number);
  return true;
}

void sendTransportError(AsyncWebSocketClient* client, uint32_t commandId,
                        const char* error) {
  if (client == nullptr) return;
  JsonDocument response;
  response["type"] = "error";
  response["protocol"] = kProtocolVersion;
  if (commandId != 0) response["commandId"] = commandId;
  response["accepted"] = false;
  response["error"] = error;
  String serialized;
  serializeJson(response, serialized);
  client->text(serialized);
}

bool requireCurrentBoot(JsonDocument& document, ControlCommand& command,
                        const char*& error) {
  if (!readUint32(document["bootId"], command.bootId) || command.bootId != bootId) {
    error = "stale_boot_id";
    return false;
  }
  return true;
}

bool requireLeaseField(JsonDocument& document, ControlCommand& command,
                       const char*& error) {
  if (!readUint32(document["lease"], command.lease)) {
    error = "invalid_lease";
    return false;
  }
  return true;
}

bool parseV2Command(AsyncWebSocketClient* client, uint8_t* data, size_t len,
                    ControlCommand& command, const char*& error,
                    bool& urgentStop) {
  urgentStop = false;
  command = ControlCommand{};
  command.receivedAt = millis();
  if (len == 0 || len > kMaxWebSocketPayload) {
    error = "payload_too_large";
    return false;
  }
  JsonDocument document;
  const DeserializationError parseError = deserializeJson(
      document, data, len, DeserializationOption::NestingLimit(6));
  if (parseError) {
    error = "malformed_json";
    return false;
  }

  command.clientId = client->id();
  command.senderOnAp = clientLooksLikeApPeer(client);
  char type[24];
  if (!copyJsonString(document["type"], type, sizeof(type))) {
    error = "invalid_type";
    return false;
  }

  // Legacy UI is permitted only to request a safety stop. It cannot start or
  // renew anything without the v2 protocol and current lease fields.
  const bool legacyStop = (strcmp(type, "stop") == 0 ||
                           strcmp(type, "stop_all") == 0) &&
                          document["protocol"].isNull();
  if (legacyStop) {
    urgentStop = true;
    return true;
  }

  uint32_t protocol = 0;
  if (!readUint32(document["protocol"], protocol) || protocol != kProtocolVersion ||
      !readUint32(document["commandId"], command.commandId)) {
    error = "unsupported_protocol";
    return false;
  }
  if (strcmp(type, "stop_all") == 0 || strcmp(type, "stop") == 0) {
    urgentStop = true;
    return true;
  }
  if (strcmp(type, "get_state") == 0) {
    command.type = CommandType::kGetState;
    return true;
  }
  if (strcmp(type, "claim_control") == 0) {
    command.type = CommandType::kClaim;
    return requireCurrentBoot(document, command, error);
  }
  if (strcmp(type, "release_control") == 0) {
    command.type = CommandType::kRelease;
    return requireCurrentBoot(document, command, error) &&
           requireLeaseField(document, command, error);
  }
  if (strcmp(type, "heartbeat") == 0) {
    command.type = CommandType::kHeartbeat;
    return requireCurrentBoot(document, command, error) &&
           requireLeaseField(document, command, error);
  }
  if (strcmp(type, "set_zero") == 0) {
    int pump = 0;
    command.type = CommandType::kSetZero;
    if (!requireCurrentBoot(document, command, error) ||
        !requireLeaseField(document, command, error) ||
        !readIntRange(document["pump"], 1, 2, pump)) {
      error = "invalid_zero";
      return false;
    }
    command.pump = static_cast<uint8_t>(pump);
    return true;
  }
  if (strcmp(type, "manual_jog") == 0) {
    int pump = 0;
    char direction[12];
    command.type = CommandType::kManualJog;
    if (!requireCurrentBoot(document, command, error) ||
        !requireLeaseField(document, command, error) ||
        !readIntRange(document["pump"], 1, 2, pump) ||
        !copyJsonString(document["direction"], direction, sizeof(direction)) ||
        !readFloatRange(document["speed"], 1.0f, kMaxSpeed, command.speed)) {
      error = "invalid_jog";
      return false;
    }
    if ((command.speed != 1600.0f && command.speed != 3200.0f) ||
        (strcmp(direction, "forward") != 0 && strcmp(direction, "back") != 0)) {
      error = "invalid_jog";
      return false;
    }
    command.pump = static_cast<uint8_t>(pump);
    command.direction = strcmp(direction, "forward") == 0 ? JogDirection::kForward
                                                            : JogDirection::kBack;
    return true;
  }
  if (strcmp(type, "manual_keepalive") == 0) {
    int pump = 0;
    command.type = CommandType::kManualKeepalive;
    if (!requireCurrentBoot(document, command, error) ||
        !requireLeaseField(document, command, error) ||
        !readIntRange(document["pump"], 1, 2, pump) ||
        !readUint32(document["jogId"], command.jogId)) {
      error = "invalid_jog_keepalive";
      return false;
    }
    command.pump = static_cast<uint8_t>(pump);
    return true;
  }
  if (strcmp(type, "manual_stop") == 0) {
    int pump = 0;
    command.type = CommandType::kManualStop;
    if (!requireCurrentBoot(document, command, error) ||
        !requireLeaseField(document, command, error) ||
        !readIntRange(document["pump"], 1, 2, pump) ||
        !readUint32(document["jogId"], command.jogId)) {
      error = "invalid_manual_stop";
      return false;
    }
    command.pump = static_cast<uint8_t>(pump);
    return true;
  }
  if (strcmp(type, "set_calibration") == 0) {
    int pump = 0;
    command.type = CommandType::kSetCalibration;
    if (!requireCurrentBoot(document, command, error) ||
        !requireLeaseField(document, command, error) ||
        !readIntRange(document["pump"], 1, 2, pump) ||
        !copyJsonString(document["syringe"], command.syringe, sizeof(command.syringe)) ||
        !readFloatRange(document["factor"], 0.5f, 2.0f, command.factor)) {
      error = "invalid_calibration";
      return false;
    }
    command.pump = static_cast<uint8_t>(pump);
    return true;
  }
  if (strcmp(type, "dual_infuse") == 0) {
    command.type = CommandType::kDualInfuse;
    if (!requireCurrentBoot(document, command, error) ||
        !requireLeaseField(document, command, error) ||
        !copyJsonString(document["syringe1"], command.syringe1, sizeof(command.syringe1)) ||
        !copyJsonString(document["syringe2"], command.syringe2, sizeof(command.syringe2)) ||
        !readFloatRange(document["totalVolume"], 0.000001f, 1000000.0f,
                        command.totalVolume) ||
        !readFloatRange(document["flowRate"], 0.000001f, 1000000.0f,
                        command.flowRate) ||
        !readIntRange(document["ratio1"], 0, 100, command.ratio1) ||
        !readIntRange(document["ratio2"], 0, 100, command.ratio2)) {
      error = "invalid_dual_infuse";
      return false;
    }
    return true;
  }
  error = "unknown_command";
  return false;
}

void requestStopAll(uint32_t clientId, uint32_t commandId) {
  // Set the dominant safety bit before handling optional reply metadata.  Even
  // if the metadata queue is contended or unavailable, loop() must stop.
  stopAllPending.store(true, std::memory_order_release);
  if (stopMetadataQueue != nullptr) {
    const StopMetadata metadata{clientId, commandId};
    xQueueOverwrite(stopMetadataQueue, &metadata);
  }
}

void handleWebSocketMessage(AsyncWebSocketClient* client, void* arg,
                            uint8_t* data, size_t len) {
  if (!controlReady) {
    sendTransportError(client, 0, "control_unavailable");
    return;
  }
  AwsFrameInfo* info = reinterpret_cast<AwsFrameInfo*>(arg);
  if (client == nullptr || info == nullptr || !info->final || info->index != 0 ||
      info->len != len || info->opcode != WS_TEXT) {
    sendTransportError(client, 0, "fragmented_or_nontext_frame");
    return;
  }
  ControlCommand command;
  const char* error = nullptr;
  bool urgentStop = false;
  if (!parseV2Command(client, data, len, command, error, urgentStop)) {
    sendTransportError(client, command.commandId,
                       error == nullptr ? "invalid_command" : error);
    return;
  }
  if (urgentStop) {
    requestStopAll(command.clientId, command.commandId);
    return;
  }
  if (commandQueue == nullptr || xQueueSend(commandQueue, &command, 0) != pdTRUE) {
    sendTransportError(client, command.commandId, "command_queue_full");
  }
}

void onWebSocketEvent(AsyncWebSocket*, AsyncWebSocketClient* client,
                      AwsEventType type, void* arg, uint8_t* data, size_t len) {
  if (client == nullptr) return;
  if (!controlReady) {
    if (type == WS_EVT_CONNECT) sendTransportError(client, 0, "control_unavailable");
    return;
  }
  if (type == WS_EVT_CONNECT) {
    const ConnectionEvent event{ConnectionType::kConnect, client->id(),
                                clientLooksLikeApPeer(client)};
    if (connectionQueue == nullptr || xQueueSend(connectionQueue, &event, 0) != pdTRUE) {
      sendTransportError(client, 0, "connection_queue_full");
    }
  } else if (type == WS_EVT_DISCONNECT) {
    // This callback deliberately does not read the lease/motion state.  The
    // loop owns that state and evaluates the current owner after dequeueing.
    const ConnectionEvent event{ConnectionType::kDisconnect, client->id(), false};
    if (connectionQueue == nullptr || xQueueSend(connectionQueue, &event, 0) != pdTRUE) {
      // Losing a disconnect notification must fail closed, but it must not
      // replace a separately pending stop_all request or its metadata.
      connectionQueueOverflow.store(true, std::memory_order_release);
    }
  } else if (type == WS_EVT_DATA) {
    handleWebSocketMessage(client, arg, data, len);
  }
}

void addStateFields(JsonDocument& response, uint32_t recipientId) {
  const uint32_t now = millis();
  response["type"] = "state";
  response["protocol"] = kProtocolVersion;
  response["bootId"] = bootId;
  response["stateVersion"] = stateVersion;
  response["clientId"] = recipientId;
  response["controllerId"] = controllerLease.ownerId;
  response["lease"] = controllerLease.ownerId == recipientId ? controllerLease.token : 0;
  response["status"] = currentStatus();
  response["motorLocked"] = motorLocked;
  response["zeroed1"] = zeroed1;
  response["zeroed2"] = zeroed2;
  response["position1"] = softwarePosition1;
  response["position2"] = softwarePosition2;
  response["manualJogActive1"] = manualJogActive1;
  response["manualJogActive2"] = manualJogActive2;
  response["jogId1"] = jogId1;
  response["jogId2"] = jogId2;
  response["stepsPerMM"] = 800.0f;
  response["travelMin1"] = kTravelMin;
  response["travelMax1"] = kTravelMax;
  response["travelMin2"] = kTravelMin;
  response["travelMax2"] = kTravelMax;
  response["jogTimeoutMs"] = kJogTimeoutMs;
  response["controllerTimeoutMs"] = kControllerTimeoutMs;
  response["runDurationMs"] = lastRun.nominalDurationMs;
  response["runElapsedMs"] = runElapsedMs(now);
  // Nominal duration follows requested flow; acceleration can increase actual time.
  response["runTimingEstimated"] = true;
  response["syringe1"] = lastRun.syringe1;
  response["syringe2"] = lastRun.syringe2;
  response["totalVolume"] = lastRun.totalVolume;
  response["flowRate"] = lastRun.flowRate;
  response["ratio1"] = lastRun.ratio1;
  response["ratio2"] = lastRun.ratio2;
  if (stopReason[0] != '\0') response["stopReason"] = stopReason;

  JsonObject factors1 = response["calibrations1"].to<JsonObject>();
  JsonObject factors2 = response["calibrations2"].to<JsonObject>();
  for (size_t i = 0; i < kSyringeCount; ++i) {
    factors1[kSyringes[i].id] = calibrations1[i];
    factors2[kSyringes[i].id] = calibrations2[i];
  }
}

void sendStateTo(uint32_t clientId, uint32_t commandId, int accepted,
                 const char* error) {
  AsyncWebSocketClient* client = ws.client(clientId);
  if (client == nullptr || client->status() != WS_CONNECTED) return;
  JsonDocument response;
  addStateFields(response, clientId);
  if (commandId != 0) response["commandId"] = commandId;
  if (accepted >= 0) response["accepted"] = accepted != 0;
  if (error != nullptr) response["error"] = error;
  String serialized;
  serializeJson(response, serialized);
  client->text(serialized);
}

void broadcastState() {
  for (uint8_t i = 0; i < kMaxTrackedClients; ++i) {
    if (clients[i].id != 0) sendStateTo(clients[i].id);
  }
}

void rejectCommand(const ControlCommand& command, const char* error) {
  sendStateTo(command.clientId, command.commandId, 0, error);
}

bool verifyOwner(const ControlCommand& command, uint32_t now) {
  return leaseMatches(controllerLease, command.clientId, command.lease, now);
}

void renewControllerAt(uint32_t receivedAt) {
  controllerLease.expiresAt = deadlineAfter(receivedAt, kControllerTimeoutMs);
}

bool acceptCommandSequence(const ControlCommand& command) {
  ClientSlot* slot = clientSlot(command.clientId, true);
  if (slot == nullptr || !commandIdIsNewer(command.commandId, slot->lastCommandId)) {
    return false;
  }
  slot->lastCommandId = command.commandId;
  return true;
}

uint32_t issueLeaseToken() {
  ++nextLeaseToken;
  if (nextLeaseToken == 0) ++nextLeaseToken;
  return nextLeaseToken;
}

bool commandFreshFor(const ControlCommand& command, uint32_t now,
                     uint32_t maximumAgeMs) {
  const uint32_t expiry = deadlineAfter(command.receivedAt, maximumAgeMs);
  return messageFresh(now, command.receivedAt, maximumAgeMs) &&
         !deadlineReached(now, expiry);
}

void processSetZero(const ControlCommand& command, uint32_t now) {
  if (!verifyOwner(command, now)) {
    rejectCommand(command, "not_controller");
    return;
  }
  if (!isIdle()) {
    rejectCommand(command, "motion_active");
    return;
  }
  if (command.pump == 1) {
    stepper1.setCurrentPosition(0);
    softwarePosition1 = 0;
    zeroed1 = true;
  } else {
    stepper2.setCurrentPosition(0);
    softwarePosition2 = 0;
    zeroed2 = true;
  }
  renewControllerAt(command.receivedAt);
  runComplete = false;
  setStopReason("");
  touchState();
  sendStateTo(command.clientId, command.commandId, 1);
  broadcastState();
}

void processManualJog(const ControlCommand& command, uint32_t now) {
  if (!commandFreshFor(command, now, kJogTimeoutMs)) {
    rejectCommand(command, "stale_command");
    return;
  }
  if (!verifyOwner(command, now)) {
    rejectCommand(command, "not_controller");
    return;
  }
  if (dualInfusionActive) {
    rejectCommand(command, "infusion_active");
    return;
  }
  const bool zeroed = command.pump == 1 ? zeroed1 : zeroed2;
  AccelStepper& stepper = command.pump == 1 ? stepper1 : stepper2;
  const long position = stepper.currentPosition();
  if (command.pump == 1) softwarePosition1 = position;
  else softwarePosition2 = position;
  if (!zeroed) {
    rejectCommand(command, "pump_not_zeroed");
    return;
  }
  if (!canJogFrom(position, command.direction, kTravelMin, kTravelMax)) {
    rejectCommand(command, "software_travel_limit");
    return;
  }
  stepper.setMaxSpeed(command.speed);
  stepper.setAcceleration(kJogAcceleration);
  // The target is exactly the nominal boundary, never a coordinate beyond it.
  stepper.moveTo(jogTarget(command.direction, kTravelMin, kTravelMax));
  if (command.pump == 1) {
    manualJogActive1 = true;
    jogId1 = command.commandId;
    jogExpires1 = deadlineAfter(command.receivedAt, kJogTimeoutMs);
  } else {
    manualJogActive2 = true;
    jogId2 = command.commandId;
    jogExpires2 = deadlineAfter(command.receivedAt, kJogTimeoutMs);
  }
  renewControllerAt(command.receivedAt);
  runComplete = false;
  setStopReason("");
  lockMotor();
  touchState();
  sendStateTo(command.clientId, command.commandId, 1);
  broadcastState();
}

void processManualKeepalive(const ControlCommand& command, uint32_t now) {
  const uint32_t renewedDeadline = deadlineAfter(command.receivedAt, kJogTimeoutMs);
  if (!commandFreshFor(command, now, kJogTimeoutMs) ||
      deadlineReached(now, renewedDeadline)) {
    rejectCommand(command, "stale_jog_keepalive");
    return;
  }
  if (!verifyOwner(command, now)) {
    rejectCommand(command, "not_controller");
    return;
  }
  const bool active = command.pump == 1 ? manualJogActive1 : manualJogActive2;
  const uint32_t activeJogId = command.pump == 1 ? jogId1 : jogId2;
  if (!active || command.jogId != activeJogId) {
    rejectCommand(command, "stale_jog_id");
    return;
  }
  // No cross-pump refresh: identity has to match the active hold exactly.
  if (command.pump == 1) jogExpires1 = renewedDeadline;
  else jogExpires2 = renewedDeadline;
  renewControllerAt(command.receivedAt);
  touchState();
  sendStateTo(command.clientId, command.commandId, 1);
}

void processManualStop(const ControlCommand& command, uint32_t now) {
  if (!verifyOwner(command, now)) {
    rejectCommand(command, "not_controller");
    return;
  }
  const bool active = command.pump == 1 ? manualJogActive1 : manualJogActive2;
  const uint32_t activeJogId = command.pump == 1 ? jogId1 : jogId2;
  if (!active || command.jogId != activeJogId) {
    rejectCommand(command, "stale_jog_id");
    return;
  }
  stopSingleJog(command.pump, "manual_stop");
  renewControllerAt(command.receivedAt);
  sendStateTo(command.clientId, command.commandId, 1);
  broadcastState();
}

void processCalibration(const ControlCommand& command, uint32_t now) {
  if (!verifyOwner(command, now)) {
    rejectCommand(command, "not_controller");
    return;
  }
  if (!isIdle()) {
    rejectCommand(command, "motion_active");
    return;
  }
  size_t index = 0;
  if (findSyringe(command.syringe, &index) == nullptr) {
    rejectCommand(command, "unknown_syringe");
    return;
  }
  if (!preferencesReady) {
    rejectCommand(command, "calibration_storage_unavailable");
    return;
  }
  char key[8];
  snprintf(key, sizeof(key), "p%u_%u", command.pump, static_cast<unsigned>(index));
  if (preferences.putFloat(key, command.factor) != sizeof(float)) {
    rejectCommand(command, "calibration_store_failed");
    return;
  }
  if (command.pump == 1) calibrations1[index] = command.factor;
  else calibrations2[index] = command.factor;
  renewControllerAt(command.receivedAt);
  touchState();
  sendStateTo(command.clientId, command.commandId, 1);
  broadcastState();
}

void processDualInfuse(const ControlCommand& command, uint32_t now) {
  if (!verifyOwner(command, now)) {
    rejectCommand(command, "not_controller");
    return;
  }
  if (!isIdle()) {
    rejectCommand(command, "motion_active");
    return;
  }
  size_t syringeIndex1 = 0;
  size_t syringeIndex2 = 0;
  const Syringe* syringe1 = findSyringe(command.syringe1, &syringeIndex1);
  const Syringe* syringe2 = findSyringe(command.syringe2, &syringeIndex2);
  if (syringe1 == nullptr || syringe2 == nullptr) {
    rejectCommand(command, "unknown_syringe");
    return;
  }
  const DosePlan plan = makeDosePlan(
      command.totalVolume, command.flowRate, command.ratio1, command.ratio2,
      stepsPerMl(*syringe1, calibrations1[syringeIndex1]),
      stepsPerMl(*syringe2, calibrations2[syringeIndex2]), kMaxSpeed);
  if (plan.error != DoseError::kNone) {
    rejectCommand(command, doseErrorText(plan.error));
    return;
  }
  if ((plan.pump1.active && (!zeroed1 || plan.pump1.volumeMl > syringe1->sizeMl)) ||
      (plan.pump2.active && (!zeroed2 || plan.pump2.volumeMl > syringe2->sizeMl))) {
    const bool needsZero = (plan.pump1.active && !zeroed1) ||
                           (plan.pump2.active && !zeroed2);
    rejectCommand(command, needsZero ? "pump_not_zeroed" : "syringe_volume_exceeded");
    return;
  }
  if ((plan.pump1.active &&
       !targetWithinTravel(softwarePosition1, plan.pump1.steps, kTravelMin, kTravelMax)) ||
      (plan.pump2.active &&
       !targetWithinTravel(softwarePosition2, plan.pump2.steps, kTravelMin, kTravelMax))) {
    rejectCommand(command, "software_travel_limit");
    return;
  }

  if (plan.pump1.active) {
    stepper1.setAcceleration(kNormalAcceleration);
    stepper1.setMaxSpeed(plan.pump1.speedStepsPerSec);
    stepper1.moveTo(softwarePosition1 + plan.pump1.steps);
  }
  if (plan.pump2.active) {
    stepper2.setAcceleration(kNormalAcceleration);
    stepper2.setMaxSpeed(plan.pump2.speedStepsPerSec);
    stepper2.moveTo(softwarePosition2 + plan.pump2.steps);
  }
  lastRun = RunParameters{};
  copyText(lastRun.syringe1, sizeof(lastRun.syringe1), command.syringe1);
  copyText(lastRun.syringe2, sizeof(lastRun.syringe2), command.syringe2);
  lastRun.totalVolume = command.totalVolume;
  lastRun.flowRate = command.flowRate;
  lastRun.ratio1 = command.ratio1;
  lastRun.ratio2 = command.ratio2;
  lastRun.nominalDurationMs = plan.nominalDurationMs;
  lastRun.startedAt = now;
  lastRun.pump1Active = plan.pump1.active;
  lastRun.pump2Active = plan.pump2.active;
  dualInfusionActive = true;
  runComplete = false;
  renewControllerAt(command.receivedAt);
  setStopReason("");
  lockMotor();
  touchState();
  sendStateTo(command.clientId, command.commandId, 1);
  broadcastState();
}

void processCommand(const ControlCommand& command) {
  // A queued command from a closed client must never replay after reconnect.
  if (!clientStillConnected(command.clientId)) return;
  if (!acceptCommandSequence(command)) {
    rejectCommand(command, "stale_command_id");
    return;
  }
  const uint32_t now = millis();
  if (!commandFreshFor(command, now, kControllerTimeoutMs)) {
    rejectCommand(command, "stale_command");
    return;
  }
  if (leaseExpired(controllerLease, now)) {
    stopAllMotion("controller_timeout");
    clearController();
    broadcastState();
  }

  switch (command.type) {
    case CommandType::kGetState:
      sendStateTo(command.clientId, command.commandId, 1);
      return;
    case CommandType::kClaim:
      if (command.bootId != bootId) {
        rejectCommand(command, "stale_boot_id");
        return;
      }
      if (controllerLease.ownerId != 0 && controllerLease.ownerId != command.clientId) {
        rejectCommand(command, "controller_busy");
        return;
      }
      if (controllerLease.ownerId == command.clientId) {
        // A repeated claim from the same live owner is idempotent.  In
        // particular, do not rotate its lease token during a manual hold,
        // which would make the active jog impossible to keep alive.
        renewControllerAt(command.receivedAt);
        touchState();
        sendStateTo(command.clientId, command.commandId, 1);
        broadcastState();
        return;
      }
      controllerLease.ownerId = command.clientId;
      controllerLease.token = issueLeaseToken();
      renewControllerAt(command.receivedAt);
      controllerOnAp = command.senderOnAp;
      if (controllerOnAp) deferStaRetriesForApController();
      touchState();
      sendStateTo(command.clientId, command.commandId, 1);
      broadcastState();
      return;
    case CommandType::kRelease:
      if (!verifyOwner(command, now)) {
        rejectCommand(command, "not_controller");
        return;
      }
      stopAllMotion("controller_released");
      clearController();
      sendStateTo(command.clientId, command.commandId, 1);
      broadcastState();
      return;
    case CommandType::kHeartbeat:
      if (!verifyOwner(command, now)) {
        rejectCommand(command, "not_controller");
        return;
      }
      // Heartbeats cannot refresh jog timers; only matching jog keepalives can.
      renewControllerAt(command.receivedAt);
      touchState();
      sendStateTo(command.clientId, command.commandId, 1);
      return;
    case CommandType::kSetZero:
      processSetZero(command, now);
      return;
    case CommandType::kManualJog:
      processManualJog(command, now);
      return;
    case CommandType::kManualKeepalive:
      processManualKeepalive(command, now);
      return;
    case CommandType::kManualStop:
      processManualStop(command, now);
      return;
    case CommandType::kSetCalibration:
      processCalibration(command, now);
      return;
    case CommandType::kDualInfuse:
      processDualInfuse(command, now);
      return;
  }
}

void processUrgentStops() {
  // A pending global stop is an unconditional dominant safety action.  Its
  // optional acknowledgement metadata is kept separately, so a stale
  // disconnect cannot overwrite it and make it disappear.
  const PendingSafetyStop pending = selectPendingSafetyStop(
      stopAllPending.exchange(false, std::memory_order_acq_rel),
      connectionQueueOverflow.exchange(false, std::memory_order_acq_rel));
  if (pending == PendingSafetyStop::kStopAll) {
    StopMetadata metadata{};
    const bool hasMetadata = stopMetadataQueue != nullptr &&
                             xQueueReceive(stopMetadataQueue, &metadata, 0) == pdTRUE;
    stopAllMotion("stop_all");
    clearController();
    // Invalidate queued starts or renewals; an urgent stop cannot sit behind
    // them and they must not replay after the new free-controller state.
    if (commandQueue != nullptr) xQueueReset(commandQueue);
    if (hasMetadata && metadata.clientId != 0) {
      sendStateTo(metadata.clientId, metadata.commandId, 1);
    }
    broadcastState();
  }
  if (pending == PendingSafetyStop::kConnectionQueueOverflow) {
    // A full callback-to-loop connection queue cannot be allowed to conceal a
    // possible owner disconnect.  Stop rather than permit stale control.
    stopAllMotion("connection_event_overflow");
    clearController();
    if (commandQueue != nullptr) xQueueReset(commandQueue);
    broadcastState();
  }
}

void serviceSafetyDeadlines(uint32_t now) {
  if (leaseExpired(controllerLease, now)) {
    stopAllMotion("controller_timeout");
    clearController();
    broadcastState();
    return;
  }
  if (manualJogActive1 && deadlineReached(now, jogExpires1)) {
    stopSingleJog(1, "jog_timeout");
    broadcastState();
  }
  if (manualJogActive2 && deadlineReached(now, jogExpires2)) {
    stopSingleJog(2, "jog_timeout");
    broadcastState();
  }
}

void serviceMotion(uint32_t now) {
  // AccelStepper mutations and run() calls occur only in this loop path.
  stepper1.run();
  stepper2.run();
  softwarePosition1 = stepper1.currentPosition();
  softwarePosition2 = stepper2.currentPosition();

  if (manualJogActive1 &&
      (jogExceededTravel(softwarePosition1, kTravelMin, kTravelMax) ||
       stepper1.distanceToGo() == 0)) {
    stopSingleJog(1, "software_travel_limit");
    broadcastState();
  }
  if (manualJogActive2 &&
      (jogExceededTravel(softwarePosition2, kTravelMin, kTravelMax) ||
       stepper2.distanceToGo() == 0)) {
    stopSingleJog(2, "software_travel_limit");
    broadcastState();
  }

  if (!dualInfusionActive) return;
  if (softwarePosition1 < kTravelMin || softwarePosition1 > kTravelMax ||
      softwarePosition2 < kTravelMin || softwarePosition2 > kTravelMax) {
    stopAllMotion("software_travel_limit");
    broadcastState();
    return;
  }
  const bool pump1Done = !lastRun.pump1Active || stepper1.distanceToGo() == 0;
  const bool pump2Done = !lastRun.pump2Active || stepper2.distanceToGo() == 0;
  if (pump1Done && pump2Done) {
    dualInfusionActive = false;
    runComplete = true;
    lastRun.elapsedMs = now - lastRun.startedAt;
    restoreNormalMotion(stepper1);
    restoreNormalMotion(stepper2);
    setStopReason("");
    unlockMotor();
    touchState();
    broadcastState();
  }
}

void drainConnectionEvents() {
  if (connectionQueue == nullptr) return;
  ConnectionEvent event;
  while (xQueueReceive(connectionQueue, &event, 0) == pdTRUE) {
    if (event.type == ConnectionType::kConnect) {
      ClientSlot* slot = clientSlot(event.clientId, true);
      if (slot != nullptr) {
        slot->onAp = event.onAp;
        // State delivery remains main-loop-only and occurs after commands.
        slot->pendingConnectState = true;
      }
    } else {
      forgetClient(event.clientId);
      // Ownership is intentionally evaluated here, in the sole main-loop
      // owner of mutable lease/motion state, rather than in the async callback.
      if (disconnectCancelsLease(controllerLease, event.clientId)) {
        stopAllMotion("controller_disconnect");
        clearController();
        if (commandQueue != nullptr) xQueueReset(commandQueue);
        broadcastState();
      }
    }
  }
}

void sendPendingConnectionStates() {
  for (uint8_t i = 0; i < kMaxTrackedClients; ++i) {
    if (clients[i].id != 0 && clients[i].pendingConnectState) {
      clients[i].pendingConnectState = false;
      sendStateTo(clients[i].id);
    }
  }
}

const char* accessPointSsid() {
  return WIFI_AP_SSID[0] == '\0' ? "Pump-Setup" : WIFI_AP_SSID;
}

const char* accessPointPassword() {
  return strlen(WIFI_AP_PASSWORD) >= 8 ? WIFI_AP_PASSWORD : "configure";
}

bool staConfigured() {
  return WIFI_STA_SSID[0] != '\0';
}

bool weakOtaPassword() {
  const String password = OTA_PASSWORD;
  return password.length() < 12 || password == "admin" ||
         password == "CHANGE_ME_OTA_PASSWORD" || password.startsWith("CHANGE_ME");
}

void queueWiFiDisconnectDiagnostic(uint16_t reason) {
  const WiFiDiagnostic diagnostic{WiFiDiagnosticType::kStaDisconnected, reason};
  if (wifiDiagnosticQueue == nullptr ||
      xQueueSend(wifiDiagnosticQueue, &diagnostic, 0) != pdTRUE) {
    wifiDiagnosticDrops.fetch_add(1, std::memory_order_relaxed);
  }
}

void onWiFiEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  // Wi-Fi callbacks only transfer immutable diagnostic data.  They never read
  // or mutate motion, lease, or connection ownership state.
  if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
    queueWiFiDisconnectDiagnostic(info.wifi_sta_disconnected.reason);
  }
}

void drainWiFiDiagnostics() {
  if (wifiDiagnosticQueue != nullptr) {
    WiFiDiagnostic diagnostic;
    while (xQueueReceive(wifiDiagnosticQueue, &diagnostic, 0) == pdTRUE) {
      if (diagnostic.type == WiFiDiagnosticType::kStaDisconnected) {
        Serial.printf("STA disconnected (reason %u)\n",
                      static_cast<unsigned>(diagnostic.reason));
      }
    }
  }
  const uint32_t dropped = wifiDiagnosticDrops.exchange(0, std::memory_order_acq_rel);
  if (dropped != 0) {
    Serial.printf("STA diagnostics dropped: %lu\n", static_cast<unsigned long>(dropped));
  }
}

void deferStaRetriesForApController() {
  if (!staConfigured() || !controllerOnAp || staDeferredForApController) return;
  // Clearing a bookkeeping boolean alone does not stop ESP32's radio retry.
  // Disable automatic reconnect and cancel an offline association attempt;
  // retain an already connected STA so the AP service remains non-disruptive.
  WiFi.setAutoReconnect(false);
  if (WiFi.status() != WL_CONNECTED) WiFi.disconnect(false, false);
  staAttemptInProgress = false;
  staDeferredForApController = true;
  if (!staDisabledLogged) {
    staDisabledLogged = true;
    Serial.println("STA retry deferred while controller is on local AP");
  }
}

void resumeStaRetriesAfterApController() {
  if (!staDeferredForApController) return;
  staDeferredForApController = false;
  staDisabledLogged = false;
  WiFi.setAutoReconnect(true);
  if (staConfigured()) {
    staAttemptInProgress = false;
    nextStaAttemptAt = millis();
    Serial.println("STA retry resumed after local-AP controller release");
  }
}

void beginStaAttempt(uint32_t now) {
  if (!staConfigured() || controllerOnAp) return;
  const wl_status_t result = WiFi.begin(WIFI_STA_SSID, WIFI_STA_PASSWORD);
  staAttemptInProgress = true;
  staAttemptStartedAt = now;
  Serial.printf("STA connection attempt started (status %d)\n", static_cast<int>(result));
}

void setupWiFi() {
  WiFi.mode(WIFI_AP_STA);
  WiFi.setAutoReconnect(true);
  WiFi.onEvent(onWiFiEvent);
  const bool apConfigOk = WiFi.softAPConfig(IPAddress(192, 168, 4, 1),
                                            IPAddress(192, 168, 4, 1),
                                            IPAddress(255, 255, 255, 0));
  const bool apStarted = WiFi.softAP(accessPointSsid(), accessPointPassword());
  accessPointActive = apStarted;
  if (!apConfigOk || !apStarted) {
    Serial.printf("AP startup failed (config=%d start=%d)\n", apConfigOk, apStarted);
  } else {
    Serial.printf("AP started at %s\n", WiFi.softAPIP().toString().c_str());
  }
  nextStaAttemptAt = millis();
  if (!staConfigured()) {
    staDisabledLogged = true;
    Serial.println("STA disabled: no local credentials configured; AP remains available");
  }
}

void serviceWiFi(uint32_t now) {
  const wl_status_t status = WiFi.status();
  if (controllerOnAp) deferStaRetriesForApController();
  // OTA is offered on the local AP as well as the STA, so it must not wait for
  // an STA connection.
  setupOTAIfPossible();
  if (status == WL_CONNECTED) {
    staAttemptInProgress = false;
    staBackoffMs = kStaRetryMinimumMs;
    if (!staConnectedLogged) {
      staConnectedLogged = true;
      Serial.println("STA connected; AP remains active");
    }
    return;
  }
  staConnectedLogged = false;
  if (!staConfigured() || controllerOnAp) return;
  if (staAttemptInProgress) {
    if (deadlineReached(now, deadlineAfter(staAttemptStartedAt, kStaAttemptWindowMs))) {
      staAttemptInProgress = false;
      nextStaAttemptAt = deadlineAfter(now, staBackoffMs);
      Serial.printf("STA attempt timed out (status %d); retry in %lu ms\n",
                    static_cast<int>(status), static_cast<unsigned long>(staBackoffMs));
      staBackoffMs = min(kStaRetryMaximumMs, staBackoffMs * 2U);
    }
    return;
  }
  if (deadlineReached(now, nextStaAttemptAt)) beginStaAttempt(now);
}

void startWebServer() {
  if (!webServerStarted) {
    server.begin();
    webServerStarted = true;
    Serial.println("HTTP server started");
  }
}

void stopWebServer(const char* reason) {
  if (!webServerStarted) return;
  ws.closeAll(1001, reason);
  server.end();
  webServerStarted = false;
}

void setupOTAIfPossible() {
  const bool staConnected = WiFi.status() == WL_CONNECTED;
  if (otaEnabled || otaDecisionLogged ||
      !otaInterfaceAvailable(staConnected, accessPointActive)) {
    return;
  }
  if (weakOtaPassword()) {
    otaDecisionLogged = true;
    Serial.println("OTA disabled: configure a non-default strong OTA password");
    return;
  }
  ArduinoOTA.setHostname(OTA_HOSTNAME);
  ArduinoOTA.setPassword(OTA_PASSWORD);
  ArduinoOTA.onStart([]() {
    otaUpdating = true;
    stopAllMotion("ota_update");
    clearController();
    digitalWrite(X_EN_PIN, HIGH);  // disable the shared driver during OTA
    motorLocked = false;
    stopWebServer("OTA in progress");
    Serial.println("OTA started: motion targets cancelled");
  });
  ArduinoOTA.onEnd([]() { Serial.println("OTA complete; reboot pending"); });
  ArduinoOTA.onError([](ota_error_t error) {
    otaUpdating = false;
    Serial.printf("OTA error %u\n", static_cast<unsigned>(error));
    startWebServer();
  });
  ArduinoOTA.begin();
  otaEnabled = true;
  if (staConnected) Serial.println("OTA enabled on STA");
  if (accessPointActive) Serial.println("OTA enabled on local AP");
}

void serveAsset(AsyncWebServerRequest* request, const char* path,
                const char* contentType) {
  AsyncWebServerResponse* response = request->beginResponse(LittleFS, path, contentType);
  response->addHeader("Cache-Control", "no-store, no-cache, must-revalidate");
  response->addHeader("ETag", "pump-protocol-2");
  response->addHeader("X-Pump-Protocol", "2");
  request->send(response);
}

void configureWebServer() {
  ws.onEvent(onWebSocketEvent);
  server.addHandler(&ws);
  server.on("/", HTTP_GET, [](AsyncWebServerRequest* request) {
    serveAsset(request, "/index.html", "text/html");
  });
  server.on("/style.css", HTTP_GET, [](AsyncWebServerRequest* request) {
    serveAsset(request, "/style.css", "text/css");
  });
  server.on("/script.js", HTTP_GET, [](AsyncWebServerRequest* request) {
    serveAsset(request, "/script.js", "application/javascript");
  });
  server.onNotFound([](AsyncWebServerRequest* request) {
    request->send(404, "text/plain", "Not found");
  });
}

void setupStepper() {
  pinMode(Z_STEP_PIN, OUTPUT);
  pinMode(Z_DIR_PIN, OUTPUT);
  pinMode(X_STEP_PIN, OUTPUT);
  pinMode(X_DIR_PIN, OUTPUT);
  pinMode(X_EN_PIN, OUTPUT);
  lockMotor();
  stepper1.setMaxSpeed(kMaxSpeed);
  stepper1.setAcceleration(kNormalAcceleration);
  stepper1.setCurrentPosition(0);
  stepper2.setMaxSpeed(kMaxSpeed);
  stepper2.setAcceleration(kNormalAcceleration);
  stepper2.setCurrentPosition(0);
  softwarePosition1 = 0;
  softwarePosition2 = 0;
  // Reboot never asserts a physical reference: zero remains false until the
  // owner explicitly sets it after local machine verification.
  zeroed1 = false;
  zeroed2 = false;
}

void loadCalibrations() {
  preferencesReady = preferences.begin("pumpcal", false);
  if (!preferencesReady) {
    Serial.println("Calibration storage unavailable; factors remain 1.0");
  }
  for (size_t i = 0; i < kSyringeCount; ++i) {
    calibrations1[i] = 1.0f;
    calibrations2[i] = 1.0f;
    if (!preferencesReady) continue;
    char key1[8];
    char key2[8];
    snprintf(key1, sizeof(key1), "p1_%u", static_cast<unsigned>(i));
    snprintf(key2, sizeof(key2), "p2_%u", static_cast<unsigned>(i));
    const float stored1 = preferences.getFloat(key1, 1.0f);
    const float stored2 = preferences.getFloat(key2, 1.0f);
    calibrations1[i] = finiteInRange(stored1, 0.5, 2.0) ? stored1 : 1.0f;
    calibrations2[i] = finiteInRange(stored2, 0.5, 2.0) ? stored2 : 1.0f;
  }
}

void setup() {
  Serial.begin(115200);
  Serial.println("Syringe pump firmware protocol v2 starting");
  Serial.printf("ESP reset reason %d\n", static_cast<int>(esp_reset_reason()));
  bootId = esp_random();
  if (bootId == 0) bootId = 1;

  commandQueue = xQueueCreate(kCommandQueueLength, sizeof(ControlCommand));
  connectionQueue = xQueueCreate(kConnectionQueueLength, sizeof(ConnectionEvent));
  stopMetadataQueue = xQueueCreate(1, sizeof(StopMetadata));
  wifiDiagnosticQueue = xQueueCreate(kConnectionQueueLength, sizeof(WiFiDiagnostic));
  controlReady = commandQueue != nullptr && connectionQueue != nullptr &&
                 stopMetadataQueue != nullptr && wifiDiagnosticQueue != nullptr;
  if (!controlReady) {
    Serial.println("Queue allocation failed: web control is disabled safely");
    if (commandQueue != nullptr) vQueueDelete(commandQueue);
    if (connectionQueue != nullptr) vQueueDelete(connectionQueue);
    if (stopMetadataQueue != nullptr) vQueueDelete(stopMetadataQueue);
    if (wifiDiagnosticQueue != nullptr) vQueueDelete(wifiDiagnosticQueue);
    commandQueue = nullptr;
    connectionQueue = nullptr;
    stopMetadataQueue = nullptr;
    wifiDiagnosticQueue = nullptr;
  }

  if (!LittleFS.begin(true)) {
    Serial.println("LittleFS mount failed; fixed UI assets unavailable");
  }
  setupStepper();
  loadCalibrations();
  setupWiFi();
  configureWebServer();
  startWebServer();
}

void loop() {
  if (otaEnabled) ArduinoOTA.handle();
  ws.cleanupClients();

  // Stop requests and disconnect ownership are resolved before commands or
  // motion. Async callbacks only enqueue data; this loop owns all control.
  processUrgentStops();
  drainConnectionEvents();
  processUrgentStops();
  if (otaUpdating) {
    yield();
    return;
  }

  serviceSafetyDeadlines(millis());
  for (uint8_t i = 0; i < kCommandQueueLength; ++i) {
    processUrgentStops();
    drainConnectionEvents();
    processUrgentStops();
    ControlCommand command;
    if (commandQueue == nullptr || xQueueReceive(commandQueue, &command, 0) != pdTRUE) break;
    processCommand(command);
  }
  processUrgentStops();
  drainConnectionEvents();
  processUrgentStops();
  // Connection snapshots and Wi-Fi diagnostics are emitted after queued
  // commands; both queues are drained before the final deadline recheck.
  sendPendingConnectionStates();
  drainWiFiDiagnostics();
  serviceWiFi(millis());
  processUrgentStops();
  drainConnectionEvents();
  processUrgentStops();

  // Do not reuse a timestamp captured at loop entry: commands/network work can
  // take time. Revalidate current deadlines immediately before run().
  const uint32_t motionNow = millis();
  serviceSafetyDeadlines(motionNow);
  serviceMotion(millis());

  static uint32_t lastStateAt = 0;
  const uint32_t interval = (dualInfusionActive || manualJogActive1 || manualJogActive2)
                                ? kStateMovingIntervalMs
                                : kStateIdleIntervalMs;
  const uint32_t stateNow = millis();
  if (static_cast<uint32_t>(stateNow - lastStateAt) >= interval) {
    lastStateAt = stateNow;
    broadcastState();
  }
}
