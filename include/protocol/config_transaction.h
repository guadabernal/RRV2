#pragma once
// Pure v2 payload codecs. No staging allocation, hash computation or activation.
#include "protocol/features.h"
namespace protocol { namespace config_wire {
constexpr uint8_t KIND = 9;
constexpr size_t MAX_DOCUMENT = 65536, MAX_CHUNK = 4051, RESULT_SIZE = 82;
enum Status : uint8_t { durable_active, invalid, unsupported, unauthorized, busy_moving,
  hash_mismatch, persistence_failed, conflict, aborted };

inline Code frameMeta(const fleet_contract::Frame &frame, Identity current, RequestMeta &out) {
  if (!fleet_contract::valid(frame) || !valid(current)) return Code::invalid;
  if (frame.version != 2 || frame.kind != KIND) return Code::unsupported;
  if (frame.robot_id != current.robot_id || frame.boot_id != current.boot_id || frame.session_id != current.session_id)
    return Code::stale;
  out = {current, frame.seq};
  return Code::ok;
}

inline bool encodeRequest(const ConfigRequest &request, uint8_t *out, size_t capacity, size_t &written) {
  written = 0;
  if (!valid(request) || !out) return false;
  size_t n = 41;
  switch (request.action) {
    case ConfigAction::begin: n += 40; break;
    case ConfigAction::chunk: n += 4 + request.data.size; break;
    case ConfigAction::commit: n += 32; break;
    case ConfigAction::abort: break;
  }
  if (capacity < n) return false;
  // Output must not alias the borrowed chunk input (see contract).
  out[0] = uint8_t(request.action); fleet::put(out + 1, request.transaction_id, 8);
  memset(out + 9, 0, 32); // Existing private seal callback fills this reserved field.
  if (request.action == ConfigAction::begin) {
    fleet::put(out + 41, request.total_bytes, 4); fleet::put(out + 45, request.schema_version, 4);
    memcpy(out + 49, request.hash.bytes, 32);
  } else if (request.action == ConfigAction::chunk) {
    fleet::put(out + 41, request.offset, 4); memcpy(out + 45, request.data.data, request.data.size);
  } else if (request.action == ConfigAction::commit) memcpy(out + 41, request.hash.bytes, 32);
  written = n;
  return true;
}

inline Code decodeRequest(const fleet_contract::Frame &frame, Identity current, bool (*authenticate)(const fleet_contract::Frame &), ConfigRequest &out) {
  ConfigRequest request = {};
  Code status = frameMeta(frame, current, request.meta);
  if (status != Code::ok) return status;
  if (frame.size < 41) return Code::invalid;
  const uint8_t *raw = frame.payload;
  if (raw[0] > 3) return Code::unsupported;
  const bool lengthOk = raw[0] == 0 ? frame.size == 81 : raw[0] == 1 ? frame.size >= 46 && frame.size <= 4096 :
    raw[0] == 2 ? frame.size == 73 : frame.size == 41;
  if (!lengthOk) return Code::invalid;
  if (!authenticate || !authenticate(frame)) return Code::unauthorized;
  request.action = ConfigAction(raw[0]); request.transaction_id = fleet::get(raw + 1, 8);
  if (request.action == ConfigAction::begin) {
    if (frame.size != 81) return Code::invalid;
    request.total_bytes = uint32_t(fleet::get(raw + 41, 4));
    request.schema_version = uint32_t(fleet::get(raw + 45, 4));
    if (request.schema_version != 1) return Code::unsupported;
    memcpy(request.hash.bytes, raw + 49, 32);
  } else if (request.action == ConfigAction::chunk) {
    if (frame.size < 46 || frame.size > 4096) return Code::invalid;
    request.offset = uint32_t(fleet::get(raw + 41, 4));
    request.data = {raw + 45, frame.size - 45};
  } else if (request.action == ConfigAction::commit) {
    if (frame.size != 73) return Code::invalid;
    memcpy(request.hash.bytes, raw + 41, 32);
  } else if (frame.size != 41) return Code::invalid;
  if (!valid(request)) return Code::invalid;
  out = request;
  return Code::ok;
}

inline bool resultValid(const ConfigResult &result) {
  if (!valid(result)) return false;
  const Revision &r = result.revision;
  return zero(r.active_hash) ? !r.config_epoch && !r.calibration_revision : r.config_epoch && r.calibration_revision;
}
inline bool encodeResult(const ConfigResult &result, uint8_t *out, size_t capacity, size_t &written) {
  written = 0;
  if (!resultValid(result) || !out || capacity < RESULT_SIZE) return false;
  out[0] = 4; fleet::put(out + 1, result.transaction_id, 8); out[9] = result.result;
  fleet::put(out + 10, result.revision.config_epoch, 4); fleet::put(out + 14, result.revision.calibration_revision, 4);
  memcpy(out + 18, result.requested_hash.bytes, 32); memcpy(out + 50, result.revision.active_hash.bytes, 32);
  written = RESULT_SIZE;
  return true;
}
inline Code decodeResult(const fleet_contract::Frame &frame, Identity current, ConfigResult &out) {
  ConfigResult result = {};
  Code status = frameMeta(frame, current, result.meta);
  if (status != Code::ok) return status;
  if (frame.size != RESULT_SIZE) return Code::invalid;
  const uint8_t *raw = frame.payload;
  if (raw[0] != 4) return Code::unsupported;
  result.transaction_id = fleet::get(raw + 1, 8); result.result = raw[9];
  result.revision.config_epoch = uint32_t(fleet::get(raw + 10, 4));
  result.revision.calibration_revision = uint32_t(fleet::get(raw + 14, 4));
  memcpy(result.requested_hash.bytes, raw + 18, 32); memcpy(result.revision.active_hash.bytes, raw + 50, 32);
  if (!resultValid(result)) return Code::invalid;
  out = result;
  return Code::ok;
}
} } // namespace protocol::config_wire
