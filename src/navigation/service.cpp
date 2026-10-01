#include "navigation/service.h"

namespace navigation {
void bindFeatureEmitter(protocol::Submit (*)(const protocol::FeatureEvent &)) {}
protocol::Result dispatchFeature(const protocol::WireReservation &, protocol::FeatureReplyBuffer &) { return {protocol::Code::unsupported}; }
void begin() {}
void service() {}
}  // namespace navigation
