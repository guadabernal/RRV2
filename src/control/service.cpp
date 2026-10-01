#include "control/service.h"
namespace control {
// Future durable work retains its request identity and emits on the owning loop.
void bindFeatureEmitter(FeatureEmitter) {}
protocol::Result dispatchFeature(const protocol::FeatureRequest &, protocol::FeatureReplyBuffer &) { return {protocol::Code::unsupported}; }
bool readRevision(protocol::Revision &) { return false; }
bool readPolicyConfig(protocol::PolicyConfig &) { return false; }
bool captureState(protocol::StateSample &) { return false; }
} // namespace control
