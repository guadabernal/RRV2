#pragma once
#include "protocol/navigation.h"

namespace navigation {
namespace wire=protocol::navigation;

struct Policy {
  protocol::Revision revision{};
  protocol::Hash digest{};
  double position_error_m=0, position_error_mps=0, position_error_per_m=0;
  double yaw_error_rad=0, yaw_error_radps=0, yaw_error_per_m=0;
  double encoder_quantization_m=0, wire_position_m=0, wire_yaw_rad=0;
  double max_deviation_m=0, endpoint_yaw_rad=0, max_travel_m=0;
  double max_speed_mps=0, max_yaw_radps=0, acceleration_mps2=0, braking_mps2=0, track_m=0;
  uint64_t max_anchor_us=0, response_us=0, max_local_us=0;
  bool isolated_local=false,disconnected_local=false;
};

struct Observation {
  protocol::Identity identity{};
  protocol::Revision revision{};
  uint64_t link=0, reset=0, odom=0, sensor=0;
  uint64_t controller=0, token=0, authority=0;
  uint64_t now_us=0, state_id=0, acquired_us=0;
  protocol::Pose2 pose{};
  bool stopped=false,transport_present=true;
};

enum class Action:uint8_t { none, stop, path_velocity, local_start };
struct Decision {
  Action action=Action::none;
  wire::Key key{};
  uint64_t generation=0;
  uint32_t index=0;
  protocol::Hash digest{};
  protocol::Velocity velocity{};
  double position_error_m=0, yaw_error_rad=0, stopping_m=0;
  uint64_t deadline=0;
  wire::Reason reason=wire::Reason::none;
};

class Owner {
 public:
  protocol::Code admitBinding(const wire::Request &,const Observation &,const Policy &)const;
  protocol::Code recordBinding(const wire::Request &,const wire::Bound &,const Observation &,const Policy &);
  protocol::Code recordAnchor(const wire::Request &,const wire::Anchored &,const Observation &);
  protocol::Code install(const wire::Request &,const Observation &);
  protocol::Code segment(const wire::Request &,const protocol::Hash &,const Observation &,const Policy &);
  protocol::Code local(const wire::Request &,const protocol::Hash &,const Observation &,const Policy &);
  protocol::Code status(const wire::Header &,const wire::Key &,wire::Status &)const;
  protocol::Code cancel(const wire::Header &,const wire::Key &,wire::Reason,Decision &);
  protocol::Code releaseGrant(const wire::Header &,const wire::GrantKey &,Decision &);
  Decision advance(const Observation &,const Policy &);
  void committed(const Decision &,protocol::Code,const Observation &);
  Decision transportRetired(const wire::Header &,const Policy &);
  Decision fence(wire::Reason);
  uint64_t generation()const{return controller_;}
  const wire::Bound *binding()const{return state_==State::empty?nullptr:&bound_;}
  const wire::Header *source()const{return state_==State::empty?nullptr:&header_;}
  const wire::Anchored *anchor()const{return anchored_?&anchor_:nullptr;}
  const wire::Grant *grant()const{return granted_?&grant_:nullptr;}
  const wire::Anchored *cachedAnchor(const wire::Header &)const;
  wire::Mode mode()const{return bind_.mode;}
 private:
  friend struct OwnerTestAccess;
  enum class State:uint8_t { empty, bound, segment_ready, tracking, stop_pending, stopping, complete, held, cancelled, local_ready, local };
  struct Terminal { wire::Header source; wire::Status result; };
  struct ObservationBoundary {
    protocol::BootIdentity boot{};
    uint64_t now_us=0,state_id=0,acquired_us=0;
  };
  wire::Header header_{};
  wire::Bind bind_{};
  wire::Bound bound_{};
  wire::Anchored anchor_{};
  wire::Segment segment_{};
  wire::Grant grant_{};
  wire::LocalStart local_{};
  wire::Status result_{};
  protocol::Hash digest_{};
  protocol::RequestId request_{};
  protocol::RequestId anchor_request_{};
  Terminal terminal_[wire::recentResults]{};
  Decision pending_{};
  ObservationBoundary observed_{};
  uint64_t controller_=0,last_clock_=0,last_commit_=0,last_state_id_=0,last_acquired_=0;
  uint64_t decision_generation_=0,pending_at_=0,pending_state_id_=0,pending_acquired_=0;
  unsigned terminal_at_=0,terminal_count_=0,vertex_=0;
  uint32_t next_index_=0;
  double travelled_=0;
  protocol::Pose2 previous_pose_{};
  protocol::Velocity previous_velocity_{};
  State state_=State::empty;
  bool anchored_=false,granted_=false,index_exhausted_=false,retired_=false;
  bool current(const Observation &,bool retired=false)const;
  bool scoped(const wire::Header &,const wire::Scope &)const;
  bool scoped(const wire::Header &,const wire::Key &)const;
  wire::Reason observationFailure(const Observation &)const;
  wire::Reason observe(const Observation &);
  void retain();
  void hold(wire::Reason);
  Decision stop(wire::Reason);
  Decision issue(Decision,const Observation &);
  bool errors(const Observation &,const Policy &,double &,double &)const;
};

bool validPathPolicy(const Policy &);
static_assert(sizeof(Owner)+sizeof(wire::Request)+sizeof(wire::Event)+wire::maxRequest<=8192,
              "navigation owner and detached parse/encode scratch budget");
}
