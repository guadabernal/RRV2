#pragma once
#include "protocol/types.h"
#include "protocol/lifecycle.h"
#include "protocol/replay.h"
#include "protocol/navigation_wire.h"
#include "protocol/contracts.h"
namespace protocol {
// Protocol-only projection; the control/config owner retains full resolved fields.
enum class ConfigReadiness : uint8_t { unconfigured, validated, staged, active, mismatch, failed };
enum class RadioPowerSave : uint8_t { none, min_modem, max_modem };
enum class RadioAddressMode : uint8_t { dhcp, static_ipv4 };
enum class RadioFallback : uint8_t { dynamic_scan };
struct IPv4 { uint8_t octets[4]; };
struct Bssid { uint8_t bytes[6]; };
struct RadioConfig {
  double tx_power_dbm; // Requested binary64, naturally aligned; never SDK readback.
  RadioPowerSave power_save;
  uint8_t bandwidth_mhz;
  RadioAddressMode address_mode;
  IPv4 address, gateway, netmask;
  uint8_t channel;
  Optional<Bssid> bssid;
  RadioFallback fallback;
};
inline uint32_t ipv4Word(const IPv4 &v) {
  return uint32_t(v.octets[0])<<24 | uint32_t(v.octets[1])<<16 |
    uint32_t(v.octets[2])<<8 | v.octets[3];
}
inline bool valid(const RadioConfig &v) {
  if(v.power_save>RadioPowerSave::max_modem || v.bandwidth_mhz!=20 ||
     !isfinite(v.tx_power_dbm) || v.tx_power_dbm<0 || v.tx_power_dbm>20 ||
     v.address_mode>RadioAddressMode::static_ipv4 || v.channel>14 ||
     v.fallback!=RadioFallback::dynamic_scan)return false;
  if(!v.bssid.present)for(auto byte:v.bssid.value.bytes)if(byte)return false;
  const uint32_t a=ipv4Word(v.address),g=ipv4Word(v.gateway),m=ipv4Word(v.netmask);
  if(v.address_mode==RadioAddressMode::dhcp)return !(a||g||m);
  const uint32_t inv=~m;
  return !(inv&(inv+1)) && (a&m)==(g&m) && (a&inv) && (a&inv)!=inv && (g&inv) && (g&inv)!=inv;
}
struct PolicyConfig {
  uint64_t robot_id;
  Revision revision;
  ConfigReadiness readiness;
  uint32_t connect_timeout_ms;
  Optional<RadioConfig> radio;
  // C++11 preserves {} and old four-field brace calls without missing-field
  // warnings. Still a detached standard-layout, trivially copyable value.
  PolicyConfig() : robot_id(0),revision{},readiness(ConfigReadiness::unconfigured),connect_timeout_ms(0),radio{} {}
  PolicyConfig(uint64_t robot, const Revision &rev, ConfigReadiness ready,
               uint32_t timeout, const Optional<RadioConfig> &requested={})
    : robot_id(robot),revision(rev),readiness(ready),connect_timeout_ms(timeout),radio(requested) {}
};
static_assert(sizeof(RadioConfig)<=48 && sizeof(PolicyConfig)<=112,"bounded policy radio projection");
inline bool valid(const PolicyConfig &v) {
  return v.robot_id && v.readiness <= ConfigReadiness::failed &&
    v.connect_timeout_ms >= 100 && v.connect_timeout_ms <= 60000 &&
    (!v.radio.present || valid(v.radio.value)) &&
    (v.readiness != ConfigReadiness::active || (v.revision.config_epoch && v.revision.calibration_revision && !zero(v.revision.active_hash)));
}
struct RequestMeta { Identity identity; uint32_t command_seq; };
inline bool valid(const RequestMeta &v) { return valid(v.identity); }
enum class ConfigAction : uint8_t { begin, chunk, commit, abort };
struct ConfigRequest { RequestMeta meta; ConfigAction action; uint64_t transaction_id; uint32_t total_bytes, schema_version; Hash hash; uint32_t offset; Bytes data; };
inline bool valid(const ConfigRequest &v) {
  return valid(v.meta) && v.action <= ConfigAction::abort && v.transaction_id && valid(v.data, 4051) &&
    (v.action == ConfigAction::begin ? v.total_bytes && v.total_bytes <= 65536 && v.schema_version == 1 : !v.total_bytes && !v.schema_version) &&
    (v.action == ConfigAction::chunk ? v.data.size && uint64_t(v.offset) + v.data.size <= 65536 : !v.offset && !v.data.size) &&
    (v.action == ConfigAction::begin || v.action == ConfigAction::commit || zero(v.hash));
}
enum class AuthorityAction : uint8_t { acquire, renew, release };
struct AuthorityRequest { RequestMeta meta; AuthorityAction action; uint64_t owner_id, authority_epoch; uint32_t config_epoch; uint16_t lease_ms; Hash active_hash; };
inline bool valid(const AuthorityRequest &v) { return valid(v.meta) && v.action <= AuthorityAction::release && v.owner_id && v.config_epoch && ((v.authority_epoch == 0) == (v.action == AuthorityAction::acquire)); }
enum class MotionOpcode : uint8_t { welcome, drive, drive_speed, stop, sensors };
struct MotionRequest {
  RequestMeta meta; MotionOpcode opcode; uint64_t owner_id, authority_epoch; uint32_t config_epoch;
  uint64_t observed_state_id; Hash active_hash; int32_t left, right; uint16_t lease_ms; bool demand;
};
inline bool valid(const MotionRequest &v) {
  int32_t lo = v.opcode == MotionOpcode::drive_speed ? -32768 : -128, hi = v.opcode == MotionOpcode::drive_speed ? 32767 : 127;
  return valid(v.meta) && v.opcode <= MotionOpcode::sensors && v.left >= lo && v.left <= hi && v.right >= lo && v.right <= hi &&
    (v.opcode == MotionOpcode::sensors || !v.demand) &&
    (v.opcode == MotionOpcode::drive || v.opcode == MotionOpcode::drive_speed || (!v.left && !v.right)) &&
    ((v.opcode != MotionOpcode::welcome && v.opcode != MotionOpcode::stop) || !v.lease_ms);
}
enum class ReservationAction : uint8_t { request, grant, release, deny };
struct WireReservation {
  RequestMeta meta; ReservationAction action; uint64_t coordinator_epoch, grant_id, owner_id, expires_us;
  Id path_id; const Id *zones; size_t zone_count;
};
inline bool valid(const WireReservation &v) {
  if (!valid(v.meta) || v.action > ReservationAction::deny || !v.coordinator_epoch || !v.owner_id || !valid(v.path_id) ||
      v.zone_count > 16 || (v.zone_count && !v.zones) || (v.action == ReservationAction::deny && v.zone_count)) return false;
  for (size_t i = 0; i < v.zone_count; ++i) { if (!valid(v.zones[i])) return false;
    for (size_t j = 0; j < i; ++j) if (equal(v.zones[i], v.zones[j])) return false; }
  return v.action == ReservationAction::request || v.action == ReservationAction::deny ? !v.grant_id && !v.expires_us : v.grant_id != 0;
}
enum class RequestKind : uint8_t { invalid, config, authority, motion, reservation, lifecycle, path };
struct FeatureRequest { RequestKind kind; union { ConfigRequest config; AuthorityRequest authority; MotionRequest motion; WireReservation reservation; LifecycleRequest lifecycle; const navigation::Request *path; };
  // Native-only, borrowed policy context; never authority or wire data.
  uint64_t selected_features = 0;
};
inline bool valid(const FeatureRequest &v) {
  switch (v.kind) { case RequestKind::path:return v.path&&navigation::valid(*v.path); case RequestKind::lifecycle: return valid(v.lifecycle); case RequestKind::config: return valid(v.config); case RequestKind::authority: return valid(v.authority);
    case RequestKind::motion: return valid(v.motion); case RequestKind::reservation: return valid(v.reservation); default: return false; }
}
struct CommandResult { RequestMeta meta; uint8_t result; };
struct ConfigResult { RequestMeta meta; uint64_t transaction_id; uint8_t result; Revision revision; Hash requested_hash; };
inline bool valid(const CommandResult &v) { return valid(v.meta); }
inline bool valid(const ConfigResult &v) { return valid(v.meta) && v.transaction_id && v.result <= 8 && (v.result || (v.revision.config_epoch && !zero(v.revision.active_hash) && equal(v.revision.active_hash, v.requested_hash))); }
struct SampleStamp {
  uint64_t acquisition_id, acquired_us; Revision revision; uint64_t native_epoch;
  SampleStamp(uint64_t id=0,uint64_t at=0,const Revision &rev={},uint64_t epoch=0):acquisition_id(id),acquired_us(at),revision(rev),native_epoch(epoch){}
};
struct StateSample { int32_t encoder_left, encoder_right, pwm_left, pwm_right; SampleStamp stamp; uint8_t body[20]={}; };
inline bool valid(const SampleStamp &v) { return v.acquisition_id != 0; }
inline bool valid(const StateSample &v) { return valid(v.stamp); }
enum class SampleKind : uint8_t { state, tof, imu };
struct Sample { Stamp stamp; uint8_t sensor_id; SampleKind kind; Bytes payload; };
inline bool valid(const Sample &v) {
  if (!valid(v.stamp) || !valid(v.payload) || v.kind > SampleKind::imu) return false;
  const char *tof[] = {"tof:0", "tof:1", "tof:2"};
  if (v.kind == SampleKind::tof && v.sensor_id >= 3) return false;
  const Id name = v.kind == SampleKind::state ? Id{"state", 5} : v.kind == SampleKind::tof ? Id{tof[v.sensor_id], 5} : Id{"imu", 3};
  return equal(v.stamp.stream, name) && (v.kind == SampleKind::tof ? v.sensor_id < 3 && v.payload.size && v.payload.data[0] == v.sensor_id :
    !v.sensor_id && v.payload.size == (v.kind == SampleKind::state ? 20u : 45u));
}
enum class EstimateStatus : uint8_t { ready, gap, uncertain, unconfigured };
struct Estimate { Stamp stamp; uint64_t odom_epoch; Pose2 pose; Velocity velocity; double covariance[9]; EstimateStatus status; };
inline bool positiveSemidefinite(const double *m) {
  if (m[1] != m[3] || m[2] != m[6] || m[5] != m[7] || m[0] < 0 || m[4] < 0 || m[8] < 0) return false;
  const size_t rows[3][3] = {{0,4,1}, {0,8,2}, {4,8,5}};
  double mantissa[3] = {}, correlation[3] = {}; int exponent[3] = {};
  for (size_t k = 0; k < 3; ++k) {
    double a = m[rows[k][0]], b = m[rows[k][1]], cross = m[rows[k][2]];
    if (!cross) continue;
    if (!a || !b) return false;
    int ea, eb, ec, e;
    double ma = frexp(a, &ea), mb = frexp(b, &eb), mc = frexp(cross, &ec);
    int sum = ea + eb, half = sum / 2; if (sum < 0 && sum % 2) --half; // floor division
    double coefficient = mc / sqrt(ma * mb) / (sum % 2 ? sqrt(2.) : 1.);
    mantissa[k] = frexp(coefficient, &e); exponent[k] = e + ec - half;
    if (exponent[k] > 1 || (exponent[k] == 1 && fabs(mantissa[k]) > .5)) return false;
    correlation[k] = ldexp(mantissa[k], exponent[k]);
  }
  const size_t pairs[3][2] = {{1,2}, {0,2}, {0,1}};
  for (size_t k = 0; k < 3; ++k) if (fabs(correlation[k]) == 1) {
    size_t l = pairs[k][0], r = pairs[k][1];
    return exponent[l] == exponent[r] && mantissa[r] == correlation[k] * mantissa[l];
  }
  double a=correlation[0], b=correlation[1], c=correlation[2];
  return fabs(c-a*b) <= sqrt((1-a)*(1+a)) * sqrt((1-b)*(1+b));
}
inline bool valid(const Estimate &v) {
  if (!valid(v.stamp) || !valid(v.pose) || !valid(v.velocity) || v.status > EstimateStatus::unconfigured) return false;
  for (double x : v.covariance) if (!isfinite(x)) return false;
  return positiveSemidefinite(v.covariance);
}
// IDs 11..13 carry u64 bits; other IDs carry signed64 bits (no narrowing cast).
struct Metric { uint16_t id; uint64_t bits; };
struct Event {
  IdentityValue identity; uint64_t event_id, occurred_us; Optional<uint64_t> received_ns, utc_ns;
  uint8_t category, reason, source; Optional<int32_t> reset_reason; int32_t sdk_code; const Metric *metrics; size_t metric_count;
};
inline bool valid(const Event &v) {
  if (!valid(v.identity) || v.identity.kind == IdentityKind::legacy || !v.event_id || v.category > 7 || v.reason > 10 || v.source > 8 ||
      v.metric_count > 16 || (v.metric_count && !v.metrics)) return false;
  for (size_t i = 0; i < v.metric_count; ++i) { auto m = v.metrics[i]; if (!m.id || m.id > 17) return false;
    if (m.id == 16 && m.bits != v.source) return false;
    if (m.id == 17 && (!v.reset_reason.present || m.bits != uint64_t(int64_t(v.reset_reason.value)))) return false;
    for (size_t j = 0; j < i; ++j) if (m.id == v.metrics[j].id) return false; }
  return true;
}
enum class FeatureKind : uint8_t { invalid, command, config, diagnostic, sample, reservation, lifecycle, pre_origin_state, replay_observation, replay_gap, path };
struct FeatureEvent { FeatureKind kind; union { CommandResult command; ConfigResult config; Event diagnostic; Sample sample; WireReservation reservation; LifecycleEvent lifecycle; PreOriginState pre_origin_state; ReplayObservation replay_observation; ReplayGap replay_gap; const navigation::Event *path; }; };
// Output size is untouched on failure. Counts include v2 header and fixed prefixes.
inline bool encodedSize(const FeatureEvent &v, size_t &out) {
  size_t n = 0;
  switch (v.kind) {
    case FeatureKind::path:if(!v.path||!navigation::valid(*v.path))return false;n=34+navigation_wire::eventSize(*v.path);break;
    case FeatureKind::replay_observation: if(!valid(v.replay_observation))return false; n=130+v.replay_observation.body.size; break;
    case FeatureKind::replay_gap: if(!valid(v.replay_gap))return false; n=162; break;
    case FeatureKind::pre_origin_state: if(!valid(v.pre_origin_state))return false; n=118; break;
    case FeatureKind::lifecycle: if(!valid(v.lifecycle))return false; n=34+lifecycleSize(v.lifecycle.kind); break;
    case FeatureKind::command: if (!valid(v.command)) return false; n = 39; break;
    case FeatureKind::config: if (!valid(v.config)) return false; n = 116; break;
    case FeatureKind::reservation:
      if (!valid(v.reservation)) return false;
      n = 73 + v.reservation.path_id.size; for (size_t i = 0; i < v.reservation.zone_count; ++i) n += 1 + v.reservation.zones[i].size; break;
    case FeatureKind::sample:
      if (!valid(v.sample) || v.sample.stamp.identity.kind != IdentityKind::connected || !v.sample.stamp.acquired_us.present ||
          !v.sample.stamp.revision.present || v.sample.payload.size > 4040) return false;
      n = 90 + v.sample.payload.size + (v.sample.stamp.native_epoch.present?8:0); break;
    case FeatureKind::diagnostic: {
      const Event &e = v.diagnostic; if (!valid(e) || e.identity.kind != IdentityKind::connected) return false;
      uint32_t mask = 0; for (size_t i = 0; i < e.metric_count; ++i) mask |= uint32_t(1) << e.metrics[i].id;
      if (!(mask & (1u << 16)) || (e.category == 5 && e.reason == 9 && (mask & 0xf800) != 0xf800)) return false;
      n = 63 + 10 * e.metric_count; break; }
    default: return false;
  }
  out = n; return true;
}
struct FeatureReplyBuffer {
  FeatureEvent events[8]; size_t count = 0, used_bytes = 0;
  // Two passes, no scratch event array; invalid input cannot partially publish.
  bool publish(const FeatureEvent *input, size_t length) {
    if (length > 8 || (length && !input)) return false;
    size_t total = 0, n = 0;
    for (size_t i = 0; i < length; ++i) { if (!encodedSize(input[i], n) || n > 4096 - total) return false; total += n; }
    if (length) memmove(events, input, length * sizeof(FeatureEvent));
    count = length; used_bytes = total; return true;
  }
};
enum class ActionKind : uint8_t { invalid, send, stop, defer_start, resume_start, set_version, close, deliver };
struct Action { ActionKind kind; const fleet_contract::Frame *frame; const FeatureEvent *event; };
inline bool encodedSize(const Action &v, size_t &out) {
  if (v.kind <= ActionKind::invalid || v.kind > ActionKind::deliver ||
      bool(v.frame) != (v.kind == ActionKind::send || v.kind == ActionKind::set_version) || bool(v.event) != (v.kind == ActionKind::deliver)) return false;
  size_t n = 0;
  if (v.frame) { if (!fleet_contract::valid(*v.frame)) return false;
    if (v.kind == ActionKind::set_version) { fleet_contract::Offer o;
      if (v.frame->version != 2 || v.frame->kind != 8 || !fleet_contract::decodeOffer(v.frame->payload, v.frame->size, o) || o.min_version != 2 || o.max_version != 2) return false; }
    n = (v.frame->version == 1 ? 26 : 34) + v.frame->size;
  } else if (v.event && !encodedSize(*v.event, n)) return false;
  out = n; return true;
}
enum class Mode : uint8_t { legacy, negotiating, active, closed };
struct Disposition {
  Mode mode = Mode::legacy; Action actions[8]; size_t count = 0, used_bytes = 0; bool dispatch_legacy = true;
  bool publish(Mode next, const Action *input, size_t length, bool legacy) {
    if (next > Mode::closed || length > 8 || (length && !input)) return false;
    size_t total = 0, n = 0;
    for (size_t i = 0; i < length; ++i) { if (!encodedSize(input[i], n) || n > 4096 - total) return false; total += n; }
    if (length) memmove(actions, input, length * sizeof(Action));
    mode = next; count = length; used_bytes = total; dispatch_legacy = legacy; return true;
  }
};
inline Result unsupported(const FeatureRequest &, FeatureReplyBuffer &) { return {Code::unsupported}; }
inline Result unsupported(const WireReservation &, FeatureReplyBuffer &) { return {Code::unsupported}; }
inline Result unsupported(const FeatureEvent &) { return {Code::unsupported}; }
inline Result unsupported(StateSample &) { return {Code::unsupported}; }
inline bool absent(PolicyConfig &) { return false; }
inline bool absent(Revision &) { return false; }
inline bool absent(uint8_t, uint8_t, uint32_t, SampleStamp &) { return false; }
struct LifecycleHooks {
  Result (*request)(const LifecycleRequest &, FeatureReplyBuffer &);
  bool (*ready)(const SampleStamp &);
  void (*admitted)(const LifecycleEvent &);
  bool (*pre_origin)(const PreOriginState &);
  LifecycleHooks(Result (*request_)(const LifecycleRequest &,FeatureReplyBuffer &)=nullptr,
                 bool (*ready_)(const SampleStamp &)=nullptr,void (*admitted_)(const LifecycleEvent &)=nullptr,
                 bool (*pre_origin_)(const PreOriginState &)=nullptr)
    :request(request_),ready(ready_),admitted(admitted_),pre_origin(pre_origin_){}
};
inline bool valid(const LifecycleHooks &v){return v.request&&v.ready&&v.admitted;}
struct FeatureHooks {
  Result (*control)(const FeatureRequest &, FeatureReplyBuffer &) = unsupported;
  const LifecycleHooks *lifecycle = nullptr;
  Result (*path)(const navigation::Request &,FeatureReplyBuffer &) = nullptr;
  Result (*navigation)(const WireReservation &, FeatureReplyBuffer &) = unsupported;
  Result (*received)(const FeatureEvent &) = unsupported;
  bool (*read_revision)(Revision &) = absent;
  Result (*capture_state)(StateSample &) = unsupported;
  // Deprecated compatibility field. Native senders never consult sequence-based proof.
  bool (*sample_stamp)(uint8_t, uint8_t, uint32_t, SampleStamp &) = absent;
  bool (*read_config)(PolicyConfig &) = absent;
};
inline bool valid(const FeatureHooks &v) { return v.control && v.navigation && v.received && v.read_revision && v.capture_state && v.sample_stamp && v.read_config; }
} // namespace protocol
