#include "control/config_storage.h"
#include <nvs_flash.h>
#include <esp_partition.h>
#include <mbedtls/sha256.h>
namespace control { namespace configuration {
namespace {
constexpr size_t kSelectorBytes = 128, kChecksumAt = 96;
const char *key(uint8_t slot) { return slot == 0 ? "document0" : "document1"; }
void putCommit(uint8_t *p, const Commit &c) {
  if (!c.present) return;
  p[0]=1;p[1]=c.slot;fleet::put(p+4,c.revision.config_epoch,4);fleet::put(p+8,c.revision.calibration_revision,4);
  memcpy(p+12,c.revision.active_hash.bytes,32);
}
bool getCommit(const uint8_t *p, Commit &c) {
  if(p[0]>1 || p[1]>1 || p[2] || p[3])return false;
  if(!p[0]) {for(size_t i=1;i<44;++i)if(p[i])return false;c={};return true;}
  c.present=true;c.slot=p[1];c.revision.config_epoch=fleet::get(p+4,4);c.revision.calibration_revision=fleet::get(p+8,4);
  memcpy(c.revision.active_hash.bytes,p+12,32);
  return c.revision.config_epoch && c.revision.calibration_revision && !protocol::zero(c.revision.active_hash);
}
}
bool NvsStorage::begin() {
  if(ready_)return true;
  const esp_partition_t *partition=esp_partition_find_first(ESP_PARTITION_TYPE_DATA,ESP_PARTITION_SUBTYPE_DATA_NVS,"nvs");
  // Never erase/repartition Wi-Fi/provisioning NVS, including on SDK errors.
  if(!partition || partition->size<0x5000 || nvs_flash_init()!=ESP_OK)return false;
  ready_=nvs_open("rrv2_config",NVS_READWRITE,&handle_)==ESP_OK;
  return ready_;
}
bool NvsStorage::admit(size_t size) {
  if(!ready_ || !size || size>kDocumentBytes)return false;
  nvs_stats_t stats={};
  // 32-byte entries, candidate data + generous blob indexes/chunk headers,
  // replacement selector, one full 126-entry GC page and 8-entry margin.
  const size_t required=(size+31)/32+8+6+126+8;
  return nvs_get_stats(nullptr,&stats)==ESP_OK && stats.free_entries>=required;
}
bool NvsStorage::selection(Selection &out) {
  if(!ready_)return false;
  uint8_t raw[kSelectorBytes]={};size_t n=sizeof(raw);
  esp_err_t result=nvs_get_blob(handle_,"selected",raw,&n);
  if(result==ESP_ERR_NVS_NOT_FOUND){out={};return true;}
  if(result!=ESP_OK || n!=sizeof(raw) || memcmp(raw,"RCF1\0\0\0\0",8))return false;
  uint8_t checksum[32];
  if(mbedtls_sha256_ret(raw,kChecksumAt,checksum,0) || memcmp(checksum,raw+kChecksumAt,32))return false;
  Selection value={};
  if(!getCommit(raw+8,value.current) || !getCommit(raw+52,value.previous) ||
     (value.previous.present && (!value.current.present || value.previous.slot==value.current.slot ||
      value.previous.revision.config_epoch>=value.current.revision.config_epoch)))return false;
  out=value;return true;
}
bool NvsStorage::read(uint8_t slot,uint8_t *out,size_t &size) {
  if(!ready_ || slot>1 || !out || size>kDocumentBytes)return false;
  return nvs_get_blob(handle_,key(slot),out,&size)==ESP_OK && size && size<=kDocumentBytes;
}
bool NvsStorage::write(uint8_t slot,const uint8_t *data,size_t size) {
  return ready_ && slot<2 && data && size && size<=kDocumentBytes &&
    nvs_set_blob(handle_,key(slot),data,size)==ESP_OK && nvs_commit(handle_)==ESP_OK;
}
bool NvsStorage::verify(uint8_t slot,const uint8_t *data,size_t size) {
  size_t n=sizeof(scratch_);
  return read(slot,scratch_,n) && n==size && !memcmp(data,scratch_,size);
}
bool NvsStorage::select(const Selection &selection) {
  if(!ready_)return false;
  uint8_t raw[kSelectorBytes]={};memcpy(raw,"RCF1",4);
  putCommit(raw+8,selection.current);putCommit(raw+52,selection.previous);
  if(mbedtls_sha256_ret(raw,kChecksumAt,raw+kChecksumAt,0))return false;
  return nvs_set_blob(handle_,"selected",raw,sizeof(raw))==ESP_OK && nvs_commit(handle_)==ESP_OK;
}
} }
