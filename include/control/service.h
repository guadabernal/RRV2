#pragma once
#include "protocol/features.h"
#define RRV2_CONTROL_LOCAL_API 1
// Actual stopped configuration, raw STATE, authority and correlated HEALTH (bits 0|1|2|3|8).
#define RRV2_CONTROL_CONFIG_FEATURES 0x0000010fu
namespace control {
namespace configuration { struct Snapshot; struct LocalConfig; }
// Borrowed immutable active snapshot; valid until the next stopped activation.
const configuration::Snapshot *activeConfiguration();
using FeatureEmitter = protocol::Submit (*)(const protocol::FeatureEvent &);
void bindFeatureEmitter(FeatureEmitter emit);
// Explicit USB operator start; bounded loop supervision and transport cleanup.
// Explicit start and continuous supervision do not imply physical validation.
protocol::Result startLocal();
void serviceLocal();
protocol::Result transportRetired();
protocol::Result dispatchFeature(const protocol::FeatureRequest &, protocol::FeatureReplyBuffer &);
// Loop-only detached projection; failure leaves output unchanged.
protocol::Result readLocalConfig(configuration::LocalConfig &);
bool readRevision(protocol::Revision &);
// Cross-task, bounded try-once committed-revision proof. False while unavailable,
// tentative or contended. No parser/motor access; success is a linearization
// point, not a promise that the revision remains active after this call.
bool configurationMatches(const protocol::Revision &);
bool readPolicyConfig(protocol::PolicyConfig &);
bool preOriginAvailable();
bool captureState(protocol::StateSample &);
protocol::Result beginReset(protocol::ResetBarrier &);
protocol::Result validateReset(const protocol::ResetBarrier &);
protocol::Result finishReset(const protocol::ResetBarrier &,const protocol::Revision &);
protocol::Result finishPreparedReset(const protocol::ResetBarrier &,const protocol::Revision &);
} // namespace control
