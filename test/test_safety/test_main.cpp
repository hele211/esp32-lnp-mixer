#include <unity.h>

#include "control_safety.h"

using namespace control_safety;

void setUp() {}
void tearDown() {}

void test_deadline_handles_millis_wraparound() {
  const uint32_t deadline = 0xfffffff0UL;
  TEST_ASSERT_FALSE(deadlineReached(0xffffffefUL, deadline));
  TEST_ASSERT_TRUE(deadlineReached(0x00000010UL, deadline));
  TEST_ASSERT_FALSE(deadlineReached(0xfffffff0UL, 0x00000010UL));
}

void test_callback_receive_time_freshness_handles_wraparound() {
  TEST_ASSERT_TRUE(messageFresh(1499, 1000, kJogTimeoutMs));
  TEST_ASSERT_TRUE(messageFresh(1500, 1000, kJogTimeoutMs));
  TEST_ASSERT_FALSE(messageFresh(1501, 1000, kJogTimeoutMs));
  TEST_ASSERT_TRUE(messageFresh(0x00000020UL, 0xfffffff0UL, 64));
}

void test_lease_expires_at_the_exact_boundary() {
  Lease lease;
  lease.ownerId = 7;
  lease.token = 41;
  lease.expiresAt = 2000;

  TEST_ASSERT_TRUE(leaseMatches(lease, 7, 41, 1999));
  TEST_ASSERT_TRUE(leaseExpired(lease, 2000));
  TEST_ASSERT_FALSE(leaseMatches(lease, 7, 41, 2000));
}

void test_wrong_owner_wrong_lease_and_stale_identity_are_rejected() {
  Lease lease;
  lease.ownerId = 7;
  lease.token = 41;
  lease.expiresAt = 2000;

  TEST_ASSERT_FALSE(leaseMatches(lease, 8, 41, 100));
  TEST_ASSERT_FALSE(leaseMatches(lease, 7, 42, 100));

  const Lease stale = lease;
  lease.token = 99;  // A re-claim/renew must invalidate a captured old token.
  TEST_ASSERT_FALSE(leaseMatches(lease, stale.ownerId, stale.token, 100));
  TEST_ASSERT_TRUE(leaseMatches(lease, 7, 99, 100));
}

void test_command_sequence_rejects_replay_and_accepts_wrap() {
  TEST_ASSERT_TRUE(commandIdIsNewer(10, 9));
  TEST_ASSERT_FALSE(commandIdIsNewer(9, 10));
  TEST_ASSERT_FALSE(commandIdIsNewer(10, 10));
  TEST_ASSERT_TRUE(commandIdIsNewer(1, 0xffffffffUL));
}

void test_jog_targets_exact_boundary_and_allows_inward_retreat() {
  TEST_ASSERT_FALSE(canJogFrom(kNominalTravelLimitSteps, JogDirection::kForward,
                               -kNominalTravelLimitSteps, kNominalTravelLimitSteps));
  TEST_ASSERT_TRUE(canJogFrom(kNominalTravelLimitSteps, JogDirection::kBack,
                              -kNominalTravelLimitSteps, kNominalTravelLimitSteps));
  TEST_ASSERT_EQUAL_INT32(kNominalTravelLimitSteps,
                          jogTarget(JogDirection::kForward,
                                    -kNominalTravelLimitSteps,
                                    kNominalTravelLimitSteps));
  TEST_ASSERT_EQUAL_INT32(-kNominalTravelLimitSteps,
                          jogTarget(JogDirection::kBack,
                                    -kNominalTravelLimitSteps,
                                    kNominalTravelLimitSteps));
  TEST_ASSERT_FALSE(targetWithinTravel(kNominalTravelLimitSteps, 1,
                                       -kNominalTravelLimitSteps,
                                       kNominalTravelLimitSteps));
}

void test_exact_boundary_is_not_a_jog_travel_violation() {
  const long minimum = -kNominalTravelLimitSteps;
  const long maximum = kNominalTravelLimitSteps;
  // serviceMotion uses this predicate after AccelStepper::run().  These exact
  // positions must leave an inward first step possible; only overshoot stops.
  TEST_ASSERT_FALSE(jogExceededTravel(minimum, minimum, maximum));
  TEST_ASSERT_FALSE(jogExceededTravel(maximum, minimum, maximum));
  TEST_ASSERT_TRUE(jogExceededTravel(minimum - 1, minimum, maximum));
  TEST_ASSERT_TRUE(jogExceededTravel(maximum + 1, minimum, maximum));
}

void test_disconnect_is_evaluated_against_current_main_loop_owner() {
  Lease lease;
  lease.ownerId = 7;
  lease.token = 41;
  lease.expiresAt = 2000;

  TEST_ASSERT_TRUE(disconnectCancelsLease(lease, 7));
  TEST_ASSERT_FALSE(disconnectCancelsLease(lease, 8));
  TEST_ASSERT_FALSE(disconnectCancelsLease(lease, 0));
  lease.ownerId = 9;  // Reclaimed before a stale disconnect is drained.
  TEST_ASSERT_FALSE(disconnectCancelsLease(lease, 7));
}

void test_explicit_stop_has_priority_over_callback_overflow_fallback() {
  TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(PendingSafetyStop::kNone),
                          static_cast<uint8_t>(selectPendingSafetyStop(false, false)));
  TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(PendingSafetyStop::kConnectionQueueOverflow),
                          static_cast<uint8_t>(selectPendingSafetyStop(false, true)));
  TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(PendingSafetyStop::kStopAll),
                          static_cast<uint8_t>(selectPendingSafetyStop(true, false)));
  TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(PendingSafetyStop::kStopAll),
                          static_cast<uint8_t>(selectPendingSafetyStop(true, true)));
}

// A computer joined directly to the pump's access point has no router to give
// the STA a connection, so OTA must not wait for the STA.
void test_ota_is_offered_on_the_local_ap_when_the_sta_is_down() {
  TEST_ASSERT_TRUE(otaInterfaceAvailable(false, true));
}

void test_ota_is_offered_on_the_sta_when_the_ap_is_unavailable() {
  TEST_ASSERT_TRUE(otaInterfaceAvailable(true, false));
}

void test_ota_is_offered_when_both_interfaces_are_up() {
  TEST_ASSERT_TRUE(otaInterfaceAvailable(true, true));
}

void test_ota_is_not_offered_when_no_interface_is_up() {
  TEST_ASSERT_FALSE(otaInterfaceAvailable(false, false));
}

void test_dose_math_preserves_requested_rate_when_achievable() {
  const DosePlan plan = makeDosePlan(10.0, 2.0, 1, 1, 100.0, 200.0,
                                     kMaxMotorSpeed);
  TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(DoseError::kNone),
                          static_cast<uint8_t>(plan.error));
  TEST_ASSERT_TRUE(plan.pump1.active);
  TEST_ASSERT_TRUE(plan.pump2.active);
  TEST_ASSERT_EQUAL_INT32(500, plan.pump1.steps);
  TEST_ASSERT_EQUAL_INT32(1000, plan.pump2.steps);
  TEST_ASSERT_FLOAT_WITHIN(0.0001f, 1.6666667f, plan.pump1.speedStepsPerSec);
  TEST_ASSERT_FLOAT_WITHIN(0.0001f, 3.3333333f, plan.pump2.speedStepsPerSec);
  TEST_ASSERT_EQUAL_UINT32(300000, plan.nominalDurationMs);
}

void test_dose_math_rejects_unachievable_rate_without_clipping() {
  const DosePlan plan = makeDosePlan(10.0, 10000.0, 1, 0, 100.0, 100.0,
                                     kMaxMotorSpeed);
  TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(DoseError::kRateUnachievable),
                          static_cast<uint8_t>(plan.error));
}

void test_dose_math_rejects_below_one_step_move() {
  const DosePlan plan = makeDosePlan(0.001, 1.0, 1, 0, 100.0, 100.0,
                                     kMaxMotorSpeed);
  TEST_ASSERT_EQUAL_UINT8(static_cast<uint8_t>(DoseError::kBelowOneStep),
                          static_cast<uint8_t>(plan.error));
}

int main(int, char**) {
  UNITY_BEGIN();
  RUN_TEST(test_deadline_handles_millis_wraparound);
  RUN_TEST(test_callback_receive_time_freshness_handles_wraparound);
  RUN_TEST(test_lease_expires_at_the_exact_boundary);
  RUN_TEST(test_wrong_owner_wrong_lease_and_stale_identity_are_rejected);
  RUN_TEST(test_command_sequence_rejects_replay_and_accepts_wrap);
  RUN_TEST(test_jog_targets_exact_boundary_and_allows_inward_retreat);
  RUN_TEST(test_exact_boundary_is_not_a_jog_travel_violation);
  RUN_TEST(test_disconnect_is_evaluated_against_current_main_loop_owner);
  RUN_TEST(test_explicit_stop_has_priority_over_callback_overflow_fallback);
  RUN_TEST(test_ota_is_offered_on_the_local_ap_when_the_sta_is_down);
  RUN_TEST(test_ota_is_offered_on_the_sta_when_the_ap_is_unavailable);
  RUN_TEST(test_ota_is_offered_when_both_interfaces_are_up);
  RUN_TEST(test_ota_is_not_offered_when_no_interface_is_up);
  RUN_TEST(test_dose_math_preserves_requested_rate_when_achievable);
  RUN_TEST(test_dose_math_rejects_unachievable_rate_without_clipping);
  RUN_TEST(test_dose_math_rejects_below_one_step_move);
  return UNITY_END();
}
