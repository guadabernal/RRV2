#pragma once
#include "protocol/features.h"
#include "protocol/lifecycle_wire.h"

namespace protocol {
constexpr size_t kActionLimit = 8, kEncodedBudget = 4096;
constexpr size_t kLegacyReceiveCapacity = fleet::HEADER_SIZE + fleet::MAX_COMMAND;
constexpr size_t kMaximumReceiveCapacity = fleet_contract::V2_HEADER + fleet::MAX_PAYLOAD;
constexpr uint32_t kFallbackConnectTimeoutMs = 5000;

struct ProtocolContext {
  IdentityValue identity;
  bool authenticated, stopped;
  uint64_t now_us;
  uint32_t connect_timeout_ms;
  Optional<PolicyConfig> config;
  uint32_t capabilities;
};
inline bool valid(const ProtocolContext &v) {
  if (!valid(v.identity) || (v.identity.kind != IdentityKind::legacy &&
      v.identity.kind != IdentityKind::connected)) return false;
  const uint64_t robot = v.identity.kind == IdentityKind::legacy ?
    v.identity.legacy.robot_id : v.identity.connected.robot_id;
  return v.config.present ? valid(v.config.value) && v.config.value.robot_id == robot &&
    v.connect_timeout_ms == v.config.value.connect_timeout_ms :
    v.connect_timeout_ms == kFallbackConnectTimeoutMs;
}

// Construct a detached context without interpreting a lookup miss as readiness.
// A successful but malformed owner output is an error, never a fallback.
inline Result makeContext(IdentityValue identity, bool authenticated, bool stopped,
                          uint64_t now_us, uint32_t capabilities,
                          const FeatureHooks &hooks, ProtocolContext &out) {
  if (!valid(hooks)) return {Code::invalid};
  ProtocolContext context = {identity, authenticated, stopped, now_us,
    kFallbackConnectTimeoutMs, {}, capabilities};
  PolicyConfig config = {};
  if (hooks.read_config(config)) {
    context.config = {true, config};
    context.connect_timeout_ms = config.connect_timeout_ms;
  }
  if (!valid(context)) return {Code::invalid};
  out = context;
  return {Code::ok};
}

// Private network callbacks. Views borrow through the immediate consumer call.
// The protocol owns credentialField, including future layout extensions; callbacks
// only compare/fill that validated slice using their privately retained secret.
struct CredentialHooks {
  bool (*authenticate)(const fleet_contract::Frame &);
  bool (*seal)(const fleet_contract::Frame &, fleet_contract::Frame &);
};
inline bool valid(const CredentialHooks &v) { return v.authenticate && v.seal; }
// Offset is absent for noncredential frames; output is unchanged on failure.
inline bool credentialField(const fleet_contract::Frame &f, Optional<size_t> &out) {
  if (!fleet_contract::valid(f)) return false;
  Optional<size_t> field = {};
  if (f.kind == fleet::HELLO) {
    if (f.version != 1 || f.size != 84) return false;
    field = {true, 4};
  } else if (f.kind == fleet::COMMAND) {
    if (!f.size) return false;
    const uint8_t op = f.payload[0];
    size_t length = 0, offset = 1;
    if (f.version == 1) {
      if (op > 6) return false;
      length = op == 6 ? 53 : fleet::commandSize(op);
      offset = op == 6 ? 1 : fleet::tokenOffset(op);
    } else {
      switch (op) {
        case fleet::WELCOME: case fleet::STOP: length = 93; break;
        case fleet::DRIVE: length = 97; break;
        case fleet::DRIVE_SPEED: length = 99; break;
        case fleet::SENSORS: length = 96; break;
        default: return false;
      }
    }
    if (f.size != length) return false;
    field = {true, offset};
  } else if(f.version==2&&f.kind>=15&&f.kind<=17){
    if(!f.size)return false;
    if(f.payload[0]<128){if(f.size!=navigation_wire::requestSize(f.kind,{f.payload,f.size}))return false;field={true,1};}
    else {navigation::Event event{};if(!navigation_wire::decodeEvent(f.kind,{f.payload,f.size},{f.robot_id,f.boot_id,f.session_id},event))return false;}
  } else if(f.version==2&&f.kind==14){
    if(!f.size)return false;
    if(f.payload[0]<128){if(f.size!=lifecycle_wire::requestSize(f.payload[0]))return false;field={true,1};}
    else if(f.payload[0]>131||f.size!=lifecycleSize(LifecycleKind(f.payload[0])))return false;
  } else if (f.version == 2 && f.kind == 10) {
    if (f.size != 87 || f.payload[0] > 2) return false;
    field = {true, 1};
  } else if (f.version == 2 && f.kind == 9) {
    if (!f.size || f.payload[0] > 4) return false;
    const uint8_t subtype = f.payload[0];
    const bool lengthOk = subtype == 0 ? f.size == 81 : subtype == 1 ?
      f.size >= 46 && f.size <= 4096 : subtype == 2 ? f.size == 73 :
      subtype == 3 ? f.size == 41 : f.size == 82;
    if (!lengthOk) return false;
    if (subtype != 4) field = {true, 9};
  }
  out = field;
  return true;
}

// Structural recognition only. The consumer must separately require advertised
// capability, completed startup, authentication, current identity and fresh seq.
inline bool canonicalHeartbeat(const fleet_contract::Frame &f) {
  if(!fleet_contract::valid(f) || f.kind!=fleet::COMMAND || f.uptime_ms ||
     f.size!=(f.version==1?37u:93u) || f.payload[0]!=fleet::WELCOME)return false;
  const size_t credential=f.version==1?5:1;
  for(size_t i=1;i<f.size;++i)
    if((i<credential||i>=credential+32)&&f.payload[i])return false;
  return true;
}

} // namespace protocol
#include "protocol/device_policy.h"
namespace protocol {

// Default remains inert; opt-in borrows explicit caller-owned state.
// No socket, hardware, clock, heap allocation, or negotiation runs here.
class SessionPolicy {
 public:
  explicit SessionPolicy(const CredentialHooks &credentials) : credentials_(credentials) {}
  size_t receive_capacity() const { return negotiated_ ? kMaximumReceiveCapacity : kLegacyReceiveCapacity; }
  uint8_t version() const { return negotiated_ ? negotiated_->version() : 1; }
  bool configure(const PolicyOptions &options, NegotiatedState &storage) {
    if (begun_ || negotiated_ || !valid(options)) return false;
    if (options.mode == NegotiationMode::legacy) return true;
    if (!storage.configure(options, credentials_, features_, this)) return false;
    negotiated_ = &storage; return true;
  }
  bool bind_features(const FeatureHooks &hooks) {
    if (!valid(hooks) || !owner()) return false;
    features_ = hooks;
    if (negotiated_) negotiated_->bind(hooks);
    return true;
  }
  Result header_size(Bytes prefix, uint16_t &out) const {
    if (!owner()) return {Code::closed};
    if (negotiated_) return negotiated_->header_size(prefix, out);
    if (!valid(prefix) || prefix.size != fleet::HEADER_SIZE ||
        prefix.data[0] != 'R' || prefix.data[1] != 'R' ||
        prefix.data[2] != version() || prefix.data[3] != fleet::COMMAND) return {Code::invalid};
    const size_t length = fleet::get(prefix.data + 4, 2);
    if (length != fleet::COMMAND_SIZE && length != fleet::SPEED_SIZE &&
        length != fleet::CONFIG_SIZE) return {Code::invalid};
    // Identity/token/replay failures belong to legacy CommandGuard, including its
    // STOP+ACK result path. Framing must not turn those into an earlier disconnect.
    out = fleet::HEADER_SIZE;
    return {Code::ok};
  }
  Result decode(Bytes raw, fleet_contract::Frame &out) const {
    if (!owner()) return {Code::closed};
    if (negotiated_) return negotiated_->decode(raw, out);
    uint16_t header = 0;
    if (!valid(raw, receive_capacity()) || raw.size < fleet::HEADER_SIZE ||
        !header_size({raw.data, fleet::HEADER_SIZE}, header).ok() ||
        raw.size != header + fleet::get(raw.data + 4, 2)) return {Code::invalid};
    fleet_contract::Frame frame;
    frame.version = version(); frame.kind = raw.data[3];
    frame.robot_id = fleet::get(raw.data + 6, 8); frame.session_id = fleet::get(raw.data + 14, 4);
    frame.seq = fleet::get(raw.data + 18, 4); frame.uptime_ms = fleet::get(raw.data + 22, 4);
    frame.payload = raw.data + header; frame.size = raw.size - header;
    out = frame; // Legacy zero/wrong identities remain CommandGuard inputs.
    return {Code::ok};
  }
  Result encode(const fleet_contract::Frame &frame, uint8_t *out, size_t capacity, size_t &written) const {
    written = 0;
    if (!owner()) return {Code::closed};
    Optional<size_t> field;
    if (frame.version != version()) return {Code::unsupported};
    if (!valid(credentials_) || !credentialField(frame, field)) return {Code::invalid};
    fleet_contract::Frame sealed;
    if (!credentials_.seal(frame, sealed)) return {Code::unauthorized};
    if (!credentialField(sealed, field) || sealed.version != frame.version ||
        sealed.kind != frame.kind || sealed.robot_id != frame.robot_id ||
        sealed.boot_id != frame.boot_id || sealed.session_id != frame.session_id ||
        sealed.seq != frame.seq || sealed.uptime_ms != frame.uptime_ms ||
        sealed.size != frame.size) return {Code::invalid};
    for (size_t i = 0; i < frame.size; ++i)
      if ((!field.present || i < field.value || i >= field.value + 32) &&
          sealed.payload[i] != frame.payload[i]) return {Code::invalid};
    if (!fleet_contract::encode(sealed, out, capacity, written)) return {Code::invalid};
    return {Code::ok};
  }
  bool authenticate(const fleet_contract::Frame &frame) const {
    Optional<size_t> field;
    return owner() && valid(credentials_) && frame.version == version() &&
      credentialField(frame, field) && credentials_.authenticate(frame);
  }
  Disposition begin(const ProtocolContext &ctx) { if (!owner()) return closed(); begun_ = true; return negotiated_ ? negotiated_->begin(ctx) : Disposition{}; }
  Disposition received(const ProtocolContext &ctx, const fleet_contract::Frame &f) { if (!owner()) return closed(); return negotiated_ ? negotiated_->received(ctx, f) : Disposition{}; }
  Disposition tick(const ProtocolContext &ctx) { if (!owner()) return closed(); return negotiated_ ? negotiated_->tick(ctx) : Disposition{}; }
  void close() { begun_ = false; if (negotiated_ && owner()) negotiated_->close(); }
  Result select_version(const fleet_contract::Frame &f) { if (!owner()) return {Code::closed}; return negotiated_ ? negotiated_->select_version(f) : Result{Code::unsupported}; }
  Result dispatch(const FeatureRequest &r, FeatureReplyBuffer &out) { if (!owner()) return {Code::closed}; return negotiated_ ? negotiated_->dispatch(r, out) : Result{Code::unsupported}; }
  Result encode_event(const FeatureEvent &e, fleet_contract::Frame &out) { if (!owner()) return {Code::closed}; return negotiated_ ? negotiated_->encode_event(e, out) : Result{Code::unsupported}; }
  Result encode_measurement(uint8_t k, Bytes p, const SampleStamp &s, fleet_contract::Frame &out) { if (!owner()) return {Code::closed}; return negotiated_ ? negotiated_->encode_measurement(k,p,s,out) : Result{Code::unsupported}; }
 private:
  bool owner() const { return !negotiated_ || negotiated_->owned_by(this); }
  static Disposition closed() { Disposition d; d.mode=Mode::closed; d.dispatch_legacy=false; return d; }
  CredentialHooks credentials_;
  FeatureHooks features_;
  NegotiatedState *negotiated_ = nullptr;
  bool begun_ = false;
};

namespace detail {
inline void erase(void *data, size_t size) {
  volatile uint8_t *p = static_cast<volatile uint8_t *>(data);
  while (size--) *p++ = 0;
}
inline bool overlaps(const void *data, size_t size, const void *owner, size_t extent) {
  if (!size) return false;
  const uintptr_t a = reinterpret_cast<uintptr_t>(data), b = reinterpret_cast<uintptr_t>(owner);
  return a >= b ? a - b < extent : b - a < size;
}
// Metadata has native typed alignment/lifetime; only character/payload bytes use
// the byte arena. Native metadata overhead is separate from the wire budget.
struct Backing {
  union Metadata { Metric metrics[16]; Id zones[16]; navigation::Event path; } metadata[kActionLimit];
  uint8_t bytes[kEncodedBudget];
  size_t used = 0;
  void clear() { erase(metadata, sizeof(metadata)); erase(bytes, sizeof(bytes)); used = 0; }
  const uint8_t *copy(const void *source, size_t length) {
    if (!length) return nullptr;
    uint8_t *target = bytes + used;
    memcpy(target, source, length); used += length;
    return target;
  }
  Id copy(Id id) { return {reinterpret_cast<const char *>(copy(id.data, id.size)), id.size}; }
  void event(FeatureEvent &out, const FeatureEvent &source, size_t slot) {
    out = source;
    if(out.kind==FeatureKind::path){metadata[slot].path=*source.path;out.path=&metadata[slot].path;
    } else if (out.kind == FeatureKind::replay_observation) {
      out.replay_observation.body.data=copy(source.replay_observation.body.data,source.replay_observation.body.size);
    } else if (out.kind == FeatureKind::sample) {
      out.sample.stamp.stream = copy(source.sample.stamp.stream);
      out.sample.payload.data = copy(source.sample.payload.data, source.sample.payload.size);
    } else if (out.kind == FeatureKind::pre_origin_state) {
      out.pre_origin_state.payload.data = copy(source.pre_origin_state.payload.data, source.pre_origin_state.payload.size);
    } else if (out.kind == FeatureKind::reservation) {
      auto &r = out.reservation;
      r.path_id = copy(source.reservation.path_id);
      for (size_t j = 0; j < r.zone_count; ++j) metadata[slot].zones[j] = copy(source.reservation.zones[j]);
      r.zones = r.zone_count ? metadata[slot].zones : nullptr;
    } else if (out.kind == FeatureKind::diagnostic) {
      auto &d = out.diagnostic;
      for (size_t j = 0; j < d.metric_count; ++j) metadata[slot].metrics[j] = source.diagnostic.metrics[j];
      d.metrics = d.metric_count ? metadata[slot].metrics : nullptr;
    }
  }
};
inline bool external(const FeatureEvent &e, const void *owner, size_t extent) {
  if (overlaps(&e, sizeof(e), owner, extent)) return false;
  if(e.kind==FeatureKind::path)return !overlaps(e.path,sizeof(*e.path),owner,extent);
  if(e.kind==FeatureKind::replay_observation)
    return !overlaps(e.replay_observation.body.data,e.replay_observation.body.size,owner,extent);
  if (e.kind == FeatureKind::sample)
    return !overlaps(e.sample.stamp.stream.data, e.sample.stamp.stream.size, owner, extent) &&
      !overlaps(e.sample.payload.data, e.sample.payload.size, owner, extent);
  if(e.kind==FeatureKind::pre_origin_state)
    return !overlaps(e.pre_origin_state.payload.data,e.pre_origin_state.payload.size,owner,extent);
  if (e.kind == FeatureKind::diagnostic)
    return !overlaps(e.diagnostic.metrics, e.diagnostic.metric_count * sizeof(Metric), owner, extent);
  if (e.kind == FeatureKind::reservation) {
    const auto &r = e.reservation;
    if (overlaps(r.path_id.data, r.path_id.size, owner, extent) ||
        overlaps(r.zones, r.zone_count * sizeof(Id), owner, extent)) return false;
    for (size_t i = 0; i < r.zone_count; ++i)
      if (overlaps(r.zones[i].data, r.zones[i].size, owner, extent)) return false;
  }
  return true;
}
} // namespace detail

// Admission is two-pass: validate bounds and reject self-aliasing, then copy with
// no possible failure. No second 10KB object ever lives on the MCU loop stack.
// These fixed objects belong in static/owner storage, not automatic callbacks.
class OwnedReplies {
 public:
  OwnedReplies() = default;
  ~OwnedReplies() { clear(); }
  OwnedReplies(const OwnedReplies &) = delete;
  OwnedReplies &operator=(const OwnedReplies &) = delete;
  OwnedReplies(OwnedReplies &&) = delete;
  OwnedReplies &operator=(OwnedReplies &&) = delete;
  const FeatureReplyBuffer &view() const { return view_; }
  bool admit(const FeatureReplyBuffer &input) {
    if (input.count > kActionLimit || detail::overlaps(&input, sizeof(input), this, sizeof(*this))) return false;
    size_t total = 0, n = 0;
    for (size_t i = 0; i < input.count; ++i) {
      if (!encodedSize(input.events[i], n) || n > kEncodedBudget - total ||
          !detail::external(input.events[i], this, sizeof(*this))) return false;
      total += n;
    }
    if (total != input.used_bytes) return false;
    clear();
    for (size_t i = 0; i < input.count; ++i) backing_.event(view_.events[i], input.events[i], i);
    view_.count = input.count; view_.used_bytes = total;
    return true;
  }
  void clear() {
    backing_.clear();
    for (auto &event : view_.events) event = {};
    view_.count = view_.used_bytes = 0;
  }
 private:
  detail::Backing backing_ = {};
  FeatureReplyBuffer view_ = {};
};

class OwnedDisposition {
 public:
  OwnedDisposition() = default;
  ~OwnedDisposition() { clear(); }
  OwnedDisposition(const OwnedDisposition &) = delete;
  OwnedDisposition &operator=(const OwnedDisposition &) = delete;
  OwnedDisposition(OwnedDisposition &&) = delete;
  OwnedDisposition &operator=(OwnedDisposition &&) = delete;
  const Disposition &view() const { return view_; }
  bool admit(const Disposition &input) {
    if (input.count > kActionLimit || input.mode > Mode::closed ||
        detail::overlaps(&input, sizeof(input), this, sizeof(*this))) return false;
    size_t total = 0, n = 0;
    for (size_t i = 0; i < input.count; ++i) {
      const Action &a = input.actions[i];
      if (!encodedSize(a, n) || n > kEncodedBudget - total) return false;
      if (a.frame && (detail::overlaps(a.frame, sizeof(*a.frame), this, sizeof(*this)) ||
          detail::overlaps(a.frame->payload, a.frame->size, this, sizeof(*this)))) return false;
      if (a.event && !detail::external(*a.event, this, sizeof(*this))) return false;
      total += n;
    }
    if (total != input.used_bytes) return false;
    clear();
    view_.mode = input.mode; view_.count = input.count;
    view_.used_bytes = input.used_bytes; view_.dispatch_legacy = input.dispatch_legacy;
    for (size_t i = 0; i < input.count; ++i) {
      const Action &a = input.actions[i];
      view_.actions[i] = a;
      if (a.frame) {
        frames_[i] = *a.frame;
        frames_[i].payload = backing_.copy(a.frame->payload, a.frame->size);
        view_.actions[i].frame = &frames_[i];
      } else if (a.event) {
        backing_.event(events_[i], *a.event, i);
        view_.actions[i].event = &events_[i];
      }
    }
    return true;
  }
  void clear() {
    backing_.clear(); view_ = {};
    for (size_t i = 0; i < kActionLimit; ++i) { frames_[i] = {}; events_[i] = {}; }
  }
 private:
  detail::Backing backing_ = {};
  Disposition view_ = {};
  fleet_contract::Frame frames_[kActionLimit];
  FeatureEvent events_[kActionLimit] = {};
};
} // namespace protocol
