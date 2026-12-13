#pragma once

#include <cmath>
#include <cstdint>
#include <limits>

namespace control_safety {

constexpr uint32_t kProtocolVersion = 2;
constexpr uint32_t kJogTimeoutMs = 500;
constexpr uint32_t kControllerTimeoutMs = 2000;
constexpr long kNominalTravelLimitSteps = 152000L;  // ±190 mm at 800 steps/mm; mechanical limit unverified.
constexpr float kMaxMotorSpeed = 6400.0f;

// Millisecond deadlines are compared with signed subtraction so normal 32-bit
// millis() wraparound works as long as individual timeouts are below 2^31 ms.
inline bool deadlineReached(uint32_t now, uint32_t deadline) {
  return static_cast<int32_t>(now - deadline) >= 0;
}

inline uint32_t deadlineAfter(uint32_t now, uint32_t timeoutMs) {
  return now + timeoutMs;
}

// Queue consumers must extend deadlines from callback receive time, rather
// than from the later dequeue time.  This prevents a stale queued keepalive
// from reviving motion after a busy loop or command backlog.
inline bool messageFresh(uint32_t now, uint32_t receivedAt, uint32_t maximumAgeMs) {
  return static_cast<uint32_t>(now - receivedAt) <= maximumAgeMs;
}

inline bool finiteInRange(double value, double minimum, double maximum) {
  return std::isfinite(value) && value >= minimum && value <= maximum;
}

inline bool strictlyPositiveFinite(double value) {
  return std::isfinite(value) && value > 0.0;
}

struct Lease {
  uint32_t ownerId = 0;
  uint32_t token = 0;
  uint32_t expiresAt = 0;
};

inline bool leaseExpired(const Lease& lease, uint32_t now) {
  return lease.ownerId != 0 && deadlineReached(now, lease.expiresAt);
}

inline bool leaseMatches(const Lease& lease, uint32_t senderId,
                         uint32_t presentedToken, uint32_t now) {
  return senderId != 0 && presentedToken != 0 &&
         lease.ownerId == senderId && lease.token == presentedToken &&
         !leaseExpired(lease, now);
}

// WebSocket disconnect ownership is evaluated in the main loop.  It must be
// based on the current owner there, never on a lease snapshot read by an async
// callback.
inline bool disconnectCancelsLease(const Lease& lease, uint32_t clientId) {
  return clientId != 0 && lease.ownerId == clientId;
}

enum class PendingSafetyStop : uint8_t {
  kNone,
  kStopAll,
  kConnectionQueueOverflow,
};

// An explicit stop_all is unconditional and always has precedence over a
// fail-closed callback queue-overflow stop.  This permits metadata channels to
// remain separate without changing the required safety action.
inline PendingSafetyStop selectPendingSafetyStop(bool stopAllPending,
                                                 bool connectionQueueOverflow) {
  if (stopAllPending) return PendingSafetyStop::kStopAll;
  return connectionQueueOverflow ? PendingSafetyStop::kConnectionQueueOverflow
                                 : PendingSafetyStop::kNone;
}

// OTA is offered on whichever interface can carry the upload: the local access
// point, which is always started, or a connected STA.  A computer joined
// directly to the pump needs no router, so OTA must not wait for the STA.
inline bool otaInterfaceAvailable(bool staConnected, bool accessPointActive) {
  return staConnected || accessPointActive;
}

// Command IDs are monotonically increasing per WebSocket identity.  This form
// also has well-defined behavior over a uint32_t sequence wrap.
inline bool commandIdIsNewer(uint32_t candidate, uint32_t previous) {
  return candidate != 0 &&
         (previous == 0 || static_cast<int32_t>(candidate - previous) > 0);
}

enum class JogDirection : int8_t {
  kBack = -1,
  kForward = 1,
};

inline bool canJogFrom(long position, JogDirection direction,
                       long travelMin, long travelMax) {
  return direction == JogDirection::kForward ? position < travelMax
                                              : position > travelMin;
}

// An exact boundary is valid while a jog is retreating inward; only a position
// beyond either nominal boundary is a travel violation.  Target completion is
// checked by the caller separately, so a just-started inward jog at a boundary
// cannot be mistaken for a completed/outward move.
inline bool jogExceededTravel(long position, long travelMin, long travelMax) {
  return position < travelMin || position > travelMax;
}

// Jogging always targets the verified software boundary, never an arbitrary
// "continuous" coordinate beyond it.  At an exact boundary, only retreat is
// permitted by canJogFrom().
inline long jogTarget(JogDirection direction, long travelMin, long travelMax) {
  return direction == JogDirection::kForward ? travelMax : travelMin;
}

inline bool targetWithinTravel(long position, long delta,
                               long travelMin, long travelMax) {
  const int64_t target = static_cast<int64_t>(position) +
                         static_cast<int64_t>(delta);
  return target >= static_cast<int64_t>(travelMin) &&
         target <= static_cast<int64_t>(travelMax);
}

enum class DoseError : uint8_t {
  kNone,
  kInvalidInput,
  kInvalidRatio,
  kBelowOneStep,
  kRateUnachievable,
  kStepOverflow,
  kDurationOverflow,
};

struct PumpDose {
  bool active = false;
  double volumeMl = 0.0;
  double flowMlPerMin = 0.0;
  long steps = 0;
  float speedStepsPerSec = 0.0f;
};

struct DosePlan {
  DoseError error = DoseError::kInvalidInput;
  PumpDose pump1;
  PumpDose pump2;
  uint32_t nominalDurationMs = 0;
};

inline DoseError calculatePumpDose(bool active, double totalVolumeMl,
                                   double totalFlowMlPerMin, int ratio,
                                   int ratioTotal, double stepsPerMl,
                                   double maxSpeedStepsPerSec,
                                   PumpDose& output) {
  output = PumpDose{};
  output.active = active;
  if (!active) {
    return DoseError::kNone;
  }
  if (!strictlyPositiveFinite(stepsPerMl) ||
      !strictlyPositiveFinite(maxSpeedStepsPerSec) || ratio <= 0 ||
      ratioTotal <= 0) {
    return DoseError::kInvalidInput;
  }

  output.volumeMl = totalVolumeMl * static_cast<double>(ratio) /
                    static_cast<double>(ratioTotal);
  output.flowMlPerMin = totalFlowMlPerMin * static_cast<double>(ratio) /
                        static_cast<double>(ratioTotal);
  const double rawSteps = output.volumeMl * stepsPerMl;
  const double requestedSpeed = output.flowMlPerMin * stepsPerMl / 60.0;
  if (!strictlyPositiveFinite(rawSteps) || !strictlyPositiveFinite(requestedSpeed)) {
    return DoseError::kInvalidInput;
  }
  if (rawSteps < 1.0) {
    return DoseError::kBelowOneStep;
  }
  if (rawSteps > static_cast<double>(std::numeric_limits<long>::max())) {
    return DoseError::kStepOverflow;
  }
  if (requestedSpeed > maxSpeedStepsPerSec) {
    // Do not clip: clipping silently delivers a lower flow than requested.
    return DoseError::kRateUnachievable;
  }

  output.steps = static_cast<long>(std::llround(rawSteps));
  if (output.steps < 1) {
    return DoseError::kBelowOneStep;
  }
  output.speedStepsPerSec = static_cast<float>(requestedSpeed);
  return DoseError::kNone;
}

inline DosePlan makeDosePlan(double totalVolumeMl, double totalFlowMlPerMin,
                             int ratio1, int ratio2, double stepsPerMl1,
                             double stepsPerMl2, double maxSpeedStepsPerSec) {
  DosePlan plan;
  if (!strictlyPositiveFinite(totalVolumeMl) ||
      !strictlyPositiveFinite(totalFlowMlPerMin) || ratio1 < 0 || ratio2 < 0 ||
      ratio1 > 100 || ratio2 > 100 || (ratio1 == 0 && ratio2 == 0)) {
    plan.error = (ratio1 < 0 || ratio2 < 0 || ratio1 > 100 || ratio2 > 100 ||
                  (ratio1 == 0 && ratio2 == 0))
                     ? DoseError::kInvalidRatio
                     : DoseError::kInvalidInput;
    return plan;
  }

  const int ratioTotal = ratio1 + ratio2;
  const double durationMs = totalVolumeMl / totalFlowMlPerMin * 60000.0;
  if (!strictlyPositiveFinite(durationMs) ||
      durationMs > static_cast<double>(std::numeric_limits<uint32_t>::max())) {
    plan.error = DoseError::kDurationOverflow;
    return plan;
  }

  plan.error = calculatePumpDose(ratio1 > 0, totalVolumeMl, totalFlowMlPerMin,
                                 ratio1, ratioTotal, stepsPerMl1,
                                 maxSpeedStepsPerSec, plan.pump1);
  if (plan.error != DoseError::kNone) {
    return plan;
  }
  plan.error = calculatePumpDose(ratio2 > 0, totalVolumeMl, totalFlowMlPerMin,
                                 ratio2, ratioTotal, stepsPerMl2,
                                 maxSpeedStepsPerSec, plan.pump2);
  if (plan.error != DoseError::kNone) {
    return plan;
  }
  plan.nominalDurationMs = static_cast<uint32_t>(std::ceil(durationMs));
  plan.error = DoseError::kNone;
  return plan;
}

inline const char* doseErrorText(DoseError error) {
  switch (error) {
    case DoseError::kNone: return "";
    case DoseError::kInvalidInput: return "invalid_dose_input";
    case DoseError::kInvalidRatio: return "invalid_ratio";
    case DoseError::kBelowOneStep: return "below_one_step";
    case DoseError::kRateUnachievable: return "flow_rate_unachievable";
    case DoseError::kStepOverflow: return "step_overflow";
    case DoseError::kDurationOverflow: return "duration_overflow";
  }
  return "invalid_dose_input";
}

}  // namespace control_safety
