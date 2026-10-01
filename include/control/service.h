#pragma once
#include "protocol/features.h"
namespace control {
using FeatureEmitter = protocol::Submit (*)(const protocol::FeatureEvent &);
void bindFeatureEmitter(FeatureEmitter emit);
protocol::Result dispatchFeature(const protocol::FeatureRequest &, protocol::FeatureReplyBuffer &);
bool readRevision(protocol::Revision &);
bool readPolicyConfig(protocol::PolicyConfig &);
bool captureState(protocol::StateSample &);
} // namespace control
