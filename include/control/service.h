#pragma once
#include "protocol/features.h"
namespace control {
namespace configuration { struct Snapshot; }
// Borrowed immutable active snapshot; valid until the next stopped activation.
const configuration::Snapshot *activeConfiguration();
using FeatureEmitter = protocol::Submit (*)(const protocol::FeatureEvent &);
void bindFeatureEmitter(FeatureEmitter emit);
protocol::Result dispatchFeature(const protocol::FeatureRequest &, protocol::FeatureReplyBuffer &);
bool readRevision(protocol::Revision &);
bool readPolicyConfig(protocol::PolicyConfig &);
bool captureState(protocol::StateSample &);
} // namespace control
