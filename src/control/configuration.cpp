#include "control/configuration.h"
#include <limits.h>
namespace control { namespace configuration {
using namespace protocol;
using namespace protocol::config_wire;
namespace {
bool same(const Revision &a, const Revision &b) {
  return a.config_epoch == b.config_epoch && a.calibration_revision == b.calibration_revision && equal(a.active_hash, b.active_hash);
}
bool same(const Commit &a, const Commit &b) {
  return a.present == b.present && (!a.present || (a.slot == b.slot && same(a.revision, b.revision)));
}
}
Engine::Engine(uint64_t robot, Storage &storage, Validation &validation, Publication &publication)
  : robot_(robot), storage_(storage), validation_(validation), publication_(publication) {}
Revision Engine::revision() const { return active() ? active()->revision : Revision{}; }
bool Engine::load(const Commit &c, Snapshot &out) {
  if (!c.present || c.slot > 1 || !c.revision.config_epoch || !c.revision.calibration_revision || zero(c.revision.active_hash)) return false;
  size_t size = kDocumentBytes;
  Hash hash = {};
  if (!storage_.read(c.slot, out.canonical, size) || !size || size > kDocumentBytes ||
      !validation_.digest(out.canonical, size, hash) || !equal(hash, c.revision.active_hash) ||
      validation_.validate(robot_, out.canonical, size, out.values) != durable_active ||
      out.values.calibration_revision != c.revision.calibration_revision) return false;
  out.robot_id = robot_; out.size = uint16_t(size); out.revision = c.revision;
  return true;
}
bool Engine::recover() {
  if (executing_ || history_size_ || active_ >= 0) return false;
  if (!publication_.enter()) return false;
  Selection selection = {};
  bool ok = storage_.selection(selection);
  if (ok && !selection.current.present && !selection.previous.present) {
    selected_ = selection;
    ok = publication_.publish(nullptr);
  } else if (ok) {
    ok = false;
    const Commit choices[] = {selection.current, selection.previous};
    for (const auto &c : choices) {
      if (!load(c, images_[0])) continue;
      // Restore the verified fallback selector before considering recovery ready.
      Selection recovered = {c, {}};
      if (!same(c, selection.current) && !storage_.select(recovered)) break;
      if (!publication_.publish(&images_[0])) break;
      active_ = 0; selected_ = same(c, selection.current) ? selection : recovered;
      ok = true; break;
    }
  }
  blocked_ = !ok;
  publication_.leave();
  return ok;
}
void Engine::finish(History &h, uint8_t outcome) {
  h.terminal = true; h.outcome = outcome; h.reported = revision();
  staged_ = -1; received_ = last_offset_ = last_size_ = 0;
}
void Engine::stop() {
  ++fence_;
  if (staged_ >= 0) finish(history_[staged_], aborted);
}
Result Engine::reply(const ConfigRequest &r, FeatureReplyBuffer &out, uint8_t status, const Hash &hash) {
  FeatureEvent e = {}; e.kind = FeatureKind::config;
  e.config = {r.meta, r.transaction_id, status, revision(), hash};
  return {out.publish(&e, 1) ? Code::ok : Code::failed};
}
uint8_t Engine::commit(History &h) {
  const int next = active_ == 0 ? 1 : 0;
  Snapshot &candidate = images_[next];
  Hash hash = {};
  if (!validation_.digest(candidate.canonical, received_, hash)) return persistence_failed;
  if (!equal(hash, h.hash)) return hash_mismatch;
  uint8_t status = validation_.validate(robot_, candidate.canonical, received_, candidate.values);
  if (status != durable_active) return status;
  if (revision().config_epoch == UINT32_MAX) return config_wire::unsupported;
  candidate.robot_id = robot_; candidate.size = uint16_t(received_);
  candidate.revision = {revision().config_epoch + 1, candidate.values.calibration_revision, hash};
  const uint64_t fence = fence_;
  if (!publication_.enter()) return busy_moving;
  // All callbacks are synchronous. A reset/STOP observer may still fence delayed
  // work; never resume after a fence, even if a candidate is already persisted.
  const uint8_t slot = selected_.current.present ? 1 - selected_.current.slot : 0;
  Selection desired = {{true, slot, candidate.revision}, selected_.current};
  bool published = false;
  bool ok = fence == fence_ && storage_.write(slot, candidate.canonical, candidate.size) &&
    fence == fence_ && storage_.verify(slot, candidate.canonical, candidate.size) && fence == fence_;
  if (ok) { published = publication_.publish(&candidate); ok = published && fence == fence_; }
  if (ok) {
    const bool saved = storage_.select(desired);
    Selection observed = {};
    // Reconcile an SDK error after durable write. Report success only after
    // actual durable selection and publication agree, irrespective of return code.
    const bool read = storage_.selection(observed);
    ok = read && same(observed.current, desired.current) && same(observed.previous, desired.previous) && fence == fence_;
    if (!saved && !read) blocked_ = true;
    if (!ok && (!read || !same(observed.current, selected_.current))) blocked_ = true;
  }
  if (ok) { active_ = next; selected_ = desired; }
  else if (published && !publication_.publish(active())) blocked_ = true;
  publication_.leave();
  return ok ? durable_active : persistence_failed;
}
Result Engine::request(const ConfigRequest &r, FeatureReplyBuffer &out) {
  if (!valid(r)) return {Code::invalid};
  if (executing_) return {Code::busy};
  if (r.meta.identity.robot_id != robot_ || (boot_ && r.meta.identity.boot_id != boot_)) return {Code::stale};
  boot_ = r.meta.identity.boot_id;
  if (blocked_) return reply(r, out, persistence_failed, r.hash);
  struct Guard { bool &flag; Guard(bool &f): flag(f) { flag = true; } ~Guard(){flag = false;} } guard(executing_);
  if (staged_ >= 0 && history_[staged_].session != r.meta.identity.session_id) stop();
  History *h = nullptr;
  for (size_t i = 0; i < history_size_; ++i) if (history_[i].transaction == r.transaction_id) h = &history_[i];
  const Hash requested = h ? h->hash : (r.action == ConfigAction::begin || r.action == ConfigAction::commit ? r.hash : Hash{});
  if (h && h->terminal) {
    bool match = r.action != ConfigAction::chunk;
    if (r.action == ConfigAction::begin) match = h->total == r.total_bytes && h->schema == r.schema_version && equal(h->hash, r.hash);
    if (r.action == ConfigAction::commit) match = equal(h->hash, r.hash);
    return reply(r, out, match && same(h->reported, revision()) ? h->outcome : conflict, requested);
  }
  if (r.action == ConfigAction::begin) {
    if (h) {
      if (h->total == r.total_bytes && h->schema == r.schema_version && equal(h->hash, r.hash)) { out.publish(nullptr, 0); return {Code::ok}; }
      finish(*h, conflict); return reply(r, out, conflict, requested);
    }
    if (staged_ >= 0) return reply(r, out, conflict, r.hash);
    if (blocked_ || r.total_bytes > kDocumentBytes || history_size_ == kHistoryEntries || !storage_.admit(r.total_bytes))
      return reply(r, out, config_wire::unsupported, r.hash);
    staged_ = int(history_size_++);
    history_[staged_] = {r.transaction_id, r.total_bytes, r.schema_version, r.meta.identity.session_id, r.hash, {}, 0, false};
    received_ = last_offset_ = last_size_ = 0;
    out.publish(nullptr, 0); return {Code::ok};
  }
  if (!h) return reply(r, out, invalid, requested);
  if (r.action == ConfigAction::abort) { finish(*h, aborted); return reply(r, out, aborted, requested); }
  if (r.action == ConfigAction::chunk) {
    uint8_t *data = images_[active_ == 0 ? 1 : 0].canonical;
    if (last_size_ && r.offset == last_offset_ && r.data.size == last_size_ && !memcmp(data + r.offset, r.data.data, r.data.size)) {
      out.publish(nullptr, 0); return {Code::ok};
    }
    if (r.offset != received_ || uint64_t(r.offset) + r.data.size > h->total) {
      finish(*h, conflict); return reply(r, out, conflict, requested);
    }
    memcpy(data + received_, r.data.data, r.data.size);
    last_offset_ = received_; last_size_ = r.data.size; received_ += r.data.size;
    out.publish(nullptr, 0); return {Code::ok};
  }
  uint8_t status = received_ != h->total ? invalid : !equal(r.hash, h->hash) ? hash_mismatch : commit(*h);
  finish(*h, status);
  return reply(r, out, status, requested);
}
} }
