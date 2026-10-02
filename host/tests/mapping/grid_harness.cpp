#include "protocol/types.h"
// Boundary counters are seeded directly only to exercise non-wrapping paths.
#define private public
#include "estimation/local_grid.h"
#undef private
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <new>
#include <limits>
#include <type_traits>
static_assert(std::is_trivially_copyable<estimation::GridSnapshot>::value,"detached grid value");
static_assert(std::is_trivially_copyable<estimation::DecodedTof>::value,"detached decoded value");
static bool noHeap=false;
void *operator new(size_t n) { assert(!noHeap); if(auto p=malloc(n)) return p; throw std::bad_alloc(); }
void *operator new[](size_t n) { return ::operator new(n); }
void operator delete(void *p) noexcept {free(p);}
void operator delete[](void *p) noexcept {free(p);}
using namespace estimation;
protocol::Revision revision() {protocol::Revision r{1,2,{}}; r.active_hash.bytes[0]=3; return r;}
LocalObservation meta(uint64_t id=1,uint64_t us=1000) {return {{7,8},revision(),1,id,us};}
struct Fixture {
  LocalGrid grid;
  int8_t cells[256], scratch[256], copy[256];
  GridConfig config{.1,16,16,uint32_t(LocalGrid::requiredBytes(16,16)),100};
  Fixture() {assert(grid.reset(config,{7,8},revision(),1,1,cells,scratch,256)); memset(copy,42,sizeof(copy));}
  GridSnapshot snap(uint64_t now=1000) {GridSnapshot out{};out.cells=copy;out.capacity=256;assert(grid.snapshot(now,out));return out;}
  void add(uint64_t id=1,uint64_t us=1000,uint8_t slot=0) {Ray r{0,0,.4,0,10};assert(grid.integrate(slot,meta(id,us),&r,1,{},us));}
};
WheelGeometry wheels() {return {.001,.001,.1,1,1,1.};}
EncoderObservation enc(uint64_t id,uint64_t time,int32_t l,int32_t r) {return {meta(id,time),l,r};}
void odomMode() {
  LocalOdometry o; assert(o.reset({7,8},revision(),1,wheels()));
  unsigned long long id,time; int l,r;
  while(scanf("%llu %llu %d %d",&id,&time,&l,&r)==4) {
    assert(o.observe(enc(id,time,l,r),time)==OdomResult::accepted);
    protocol::Pose2 p{};assert(o.poseAt(time,p));printf("%.17g %.17g %.17g\n",p.x_m,p.y_m,p.yaw_rad);
  }
}
void projectMode() {
  TofGeometry g{}; unsigned rows,exclude,axis;int hs,vs;
  assert(scanf("%u %u %u %d %d",&rows,&exclude,&axis,&hs,&vs)==5);
  g.rows=rows;g.excluded_bottom_rows=exclude;g.horizontal_is_row=axis;g.horizontal_sign=hs;g.vertical_sign=vs;
  for(auto &v:g.translation) assert(scanf("%lf",&v)==1);
  for(auto &v:g.rotation) assert(scanf("%lf",&v)==1);
  assert(scanf("%lf %lf %lf %lf %lf %lf",&g.horizontal_fov,&g.vertical_fov,&g.min_range,&g.max_range,&g.scale,&g.offset)==6);
  int16_t mm[64]{};uint8_t st[64]{};Ray rays[64]{};
  for(unsigned i=0;i<rows*rows;++i) {int d,s;assert(scanf("%d %d",&d,&s)==2);mm[i]=d;st[i]=s;}
  size_t count=99; assert(project(g,mm,st,rows*rows,rays,64,count));
  printf("%zu\n",count);for(size_t i=0;i<count;++i) printf("%.17g %.17g %.17g %.17g %u\n",rays[i].origin_x,rays[i].origin_y,rays[i].hit_x,rays[i].hit_y,rays[i].occupied_increment);
}
void decodeMode(bool projection) {
  unsigned sensor,rows;assert(scanf("%u %u",&sensor,&rows)==2);
  static uint8_t bytes[4097];size_t size=0;unsigned value;
  while(scanf("%x",&value)==1) {assert(size<sizeof(bytes)&&value<=255);bytes[size++]=uint8_t(value);}
  DecodedTof out{};out.wire_sequence=123;DecodedTof before=out;noHeap=true;
  if(!decodeTof(uint8_t(sensor),{bytes,size},meta(),out)) {assert(!memcmp(&out,&before,sizeof(out)));puts("invalid");return;}
  if(projection){
    TofGeometry g{};g.rows=uint8_t(rows);g.horizontal_sign=g.vertical_sign=1;g.horizontal_fov=.8;g.vertical_fov=.4;
    g.max_range=4;g.scale=1;g.rotation[0]=g.rotation[4]=g.rotation[8]=1;
    Ray rays[64];size_t n=123;
    if(!project(g,uint8_t(sensor),out,rays,64,n)){assert(n==123);puts("invalid");return;}
    printf("%zu\n",n);for(size_t i=0;i<n;++i)printf("%.17g %.17g %.17g %.17g %u\n",rays[i].origin_x,rays[i].origin_y,rays[i].hit_x,rays[i].hit_y,rays[i].occupied_increment);
    return;
  }
  printf("%u %u %u %d %u %u %u %u %u %u %u %u %u %u %u\n",out.sensor_id,out.wire_sequence,out.serialized_ms,int(out.silicon_temp),out.resolution,out.targets_per_zone,out.led_state,out.led_duty,out.led_transition,out.sharpener,out.target_order,out.ranging_mode,out.integration_ms,out.ranging_freq,out.tag_size);
  for(unsigned i=0;i<out.tag_size;++i)printf("%02x",out.tag[i]);puts("");
  for(unsigned z=0;z<out.resolution;++z){auto &zone=out.zones[z];printf("%u %u %u",zone.ambient,zone.spads,zone.targets_detected);
    for(unsigned t=0;t<out.targets_per_zone;++t){auto &v=zone.targets[t];printf(" %u %u %d %u %u",v.signal,v.sigma,int(v.distance_mm),v.status,v.reflectance);}puts("");}
  assert(out.observation.acquisition_id==1&&out.observation.acquired_us==1000&&out.observation.boot.boot_id==8);
  memset(bytes,0,sizeof(bytes));assert(out.wire_sequence==UINT32_MAX); // detached from input
}
void traceMode() {
  unsigned width,height,repeats;double scale;Ray ray{};
  assert(scanf("%u %u %lf %lf %lf %lf %lf %u",&width,&height,&scale,
    &ray.origin_x,&ray.origin_y,&ray.hit_x,&ray.hit_y,&repeats)==8);
  assert(width && width<=256 && height && height<=256 && repeats && repeats<=40);
  static int8_t cells[65538],scratch[65538],copy[65536];
  const size_t n=size_t(width)*height;cells[0]=cells[n+1]=scratch[0]=scratch[n+1]=37;
  LocalGrid grid;GridConfig c{scale,uint16_t(width),uint16_t(height),uint32_t(LocalGrid::requiredBytes(width,height)),100};
  noHeap=true;assert(grid.reset(c,{7,8},revision(),1,1,cells+1,scratch+1,n));ray.occupied_increment=10;
  for(unsigned i=1;i<=repeats;++i)assert(grid.integrate(0,meta(i,1000+i),&ray,1,{},1000+i));
  GridSnapshot out{};out.cells=copy;out.capacity=n;assert(grid.snapshot(1000+repeats,out));
  assert(cells[0]==37 && cells[n+1]==37 && scratch[0]==37 && scratch[n+1]==37);
  printf("%.17g %.17g\n",out.origin.x_m,out.origin.y_m);
  for(size_t i=0;i<n;++i)printf("%d%c",int(copy[i]),i+1==n?'\n':' ');
}
int main(int argc,char **argv) {
  assert(argc==2);const char *s=argv[1];
  if(!strcmp(s,"trace")) {traceMode();return 0;}
  if(!strcmp(s,"odom")) {odomMode();return 0;}
  if(!strcmp(s,"project")) {projectMode();return 0;}
  if(!strcmp(s,"decode")||!strcmp(s,"decoded_project")) {decodeMode(!strcmp(s,"decoded_project"));return 0;}
  noHeap=true;
  if(!strcmp(s,"decode_bounds")) {
    static uint8_t body[3191]{};body[0]=body[1]=1;body[11]=64;body[12]=4;body[21]=32;
    DecodedTof out{};out.wire_sequence=77;auto before=out;
    for(size_t size=0;size<3190;++size){assert(!decodeTof(0,{body,size},meta(),out));assert(!memcmp(&out,&before,sizeof(out)));}
    assert(!decodeTof(0,{body,3191},meta(),out));assert(!decodeTof(0,{nullptr,3190},meta(),out));
    for(unsigned bad=0;bad<7;++bad){auto m=meta();switch(bad){case 0:m.boot.robot_id=0;break;case 1:m.boot.boot_id=0;break;case 2:m.revision.active_hash={};break;case 3:m.revision.config_epoch=0;break;case 4:m.generation=0;break;case 5:m.acquisition_id=0;break;case 6:m.acquired_us=0;break;}
      assert(!decodeTof(0,{body,3190},m,out));assert(!memcmp(&out,&before,sizeof(out)));}
    auto original=meta(UINT64_MAX,UINT64_MAX);assert(decodeTof(2,{body,3190},original,out));assert(out.observation.acquisition_id==UINT64_MAX&&out.observation.acquired_us==UINT64_MAX);
    memcpy(&out,body,3190);const auto aliased=out;
    assert(!decodeTof(0,{reinterpret_cast<const uint8_t*>(&out),3190},meta(),out));assert(!memcmp(&out,&aliased,sizeof(out)));
    assert(decodeTof(2,{body,3190},original,out));
    TofGeometry g{};Ray rays[64]{};size_t n=99;assert(!project(g,1,out,rays,64,n)&&n==99);
  } else if(!strcmp(s,"metadata")) {
    LocalEstimate unknown{};GridSnapshot unconfigured{};assert(unknown.status==LocalStatus::unconfigured&&!unknown.age_us.present&&unconfigured.status==LocalStatus::unconfigured&&!unconfigured.age_us.present);
    LocalOdometry odom;assert(odom.reset({7,8},revision(),1,wheels()));unknown.odom_epoch=123;auto before=unknown;
    assert(!odom.snapshot(1000,unknown)&&!memcmp(&unknown,&before,sizeof(unknown)));
    assert(odom.observe(enc(1,1000,0,0),1000)==OdomResult::accepted);assert(odom.snapshot(1200,unknown));
    assert(unknown.status==LocalStatus::uncertain&&unknown.age_us.present&&unknown.age_us.value==200&&unknown.observation.acquired_us==1000);
    assert(odom.snapshot(999,unknown)&&!unknown.age_us.present&&unknown.observation.acquired_us==1000);
    assert(odom.observe(enc(2,2000,INT32_MIN,0),2000)==OdomResult::gap);assert(odom.snapshot(2000,unknown)&&unknown.status==LocalStatus::gap&&unknown.observation.acquisition_id==1);
    Fixture f;f.add(8,1000,0);f.add(4,2000,2);auto snap=f.snap(2100);
    assert(snap.status==LocalStatus::uncertain&&snap.age_us.present&&snap.age_us.value==100);
    assert(snap.observations[0].present&&snap.observations[0].value.acquisition_id==8&&snap.observations[0].value.acquired_us==1000);
    assert(!snap.observations[1].present&&snap.observations[2].present&&snap.observations[2].value.acquisition_id==4);
    assert(snap.observations[2].value.generation==1&&snap.observations[2].value.boot.boot_id==8);
  } else if(!strcmp(s,"unknown")) {
    Fixture f;GridSnapshot out{};out.cells=f.copy;out.capacity=256;out.grid_revision=77;
    auto before=out;assert(!f.grid.snapshot(1000,out));assert(!memcmp(&before,&out,sizeof(out)));for(auto v:f.copy) assert(v==42);
    assert(f.grid.integrate(0,meta(),nullptr,0,{},1000));f.snap();for(auto v:f.copy) assert(v==-1);
  } else if(!strcmp(s,"rays")) {
    Fixture f;f.add();auto out=f.snap();assert(out.oldest_us==1000 && out.generation==1 && out.odom_epoch==1);
    unsigned occupied=0,free=0,unknown=0;for(auto v:f.copy) {occupied+=v==60;free+=v==45;unknown+=v==-1;}
    assert(occupied==1 && free>0 && occupied+free+unknown==256);
    for(unsigned i=2;i<40;++i) f.add(i,1000+i);
    f.snap(1039);bool sat=false,zero=false;for(auto v:f.copy) {assert(v>=-1 && v<=100);sat|=v==100;zero|=v==0;}assert(sat && zero);
  } else if(!strcmp(s,"roll")) {
    Fixture f;f.add();auto a=f.snap();int8_t original[256];memcpy(original,f.copy,256);
    assert(f.grid.integrate(0,meta(2,2000),nullptr,0,{.2,0,0},2000));auto b=f.snap(2000);
    assert(fabs(b.origin.x_m-a.origin.x_m-.2)<1e-12);
    for(unsigned y=0;y<16;++y) for(unsigned x=0;x<16;++x) assert(f.copy[y*16+x]==(x+2<16 ? original[y*16+x+2]:-1));
    assert(f.grid.integrate(0,meta(3,3000),nullptr,0,{100,100,0},3000));f.snap(3000);for(auto v:f.copy) assert(v==-1);
  } else if(!strcmp(s,"clipped")) {
    Fixture f;Ray rays[]={{-1000000,0,1000000,0,10},{100,100,101,101,10},{0,-1000000,0,1000000,10}};
    assert(f.grid.integrate(0,meta(),rays,3,{},1000));f.snap();unsigned known=0;for(auto v:f.copy) {assert(v==-1 || v<=45);known+=v>=0;}assert(known==31);
  } else if(!strcmp(s,"aging")) {
    Fixture f;f.add();assert(f.grid.integrate(1,meta(1,100000),nullptr,0,{},100000));f.snap(100000);
    GridSnapshot out{};out.cells=f.copy;out.capacity=256;assert(!f.grid.snapshot(101001,out));
    assert(f.grid.expire(101001));f.snap(101001);for(auto v:f.copy) assert(v==-1);
    assert(!f.grid.snapshot(200001,out));assert(!f.grid.expire(100000));
  } else if(!strcmp(s,"batch_atomic")) {
    Fixture f;f.add();int8_t before[256];memcpy(before,f.cells,256);auto version=f.grid.grid_revision_;
    Ray rays[]={{0,0,.3,0,10},{0,0,std::numeric_limits<double>::quiet_NaN(),0,10}};
    assert(!f.grid.integrate(0,meta(2,2000),rays,2,{},2000));assert(!memcmp(before,f.cells,256));assert(version==f.grid.grid_revision_ && f.grid.ids_[0]==1);
    rays[1].hit_x=.2;assert(f.grid.integrate(0,meta(2,2000),rays,2,{},2000));
  } else if(!strcmp(s,"fences")) {
    Fixture f;f.add();Ray ray{0,0,.3,0,10};
    for(unsigned bad=0;bad<9;++bad) {auto m=meta(2,2000);switch(bad) {case 0:++m.boot.boot_id;break;case 1:++m.revision.config_epoch;break;case 2:++m.revision.calibration_revision;break;case 3:++m.revision.active_hash.bytes[1];break;case 4:++m.generation;break;case 5:m.acquisition_id=1;break;case 6:m.acquired_us=1000;break;case 7:m.acquired_us=0;break;case 8:m.acquired_us=2001;break;}
      assert(!f.grid.integrate(0,m,&ray,1,{},2000));assert(f.grid.ids_[0]==1);}
    assert(!f.grid.integrate(0,meta(2,2000),&ray,1,{},200001));assert(f.grid.integrate(1,meta(),&ray,1,{},1000));
    assert(!f.grid.reset(f.config,{7,8},revision(),1,1,f.cells,f.scratch,256));
    assert(f.grid.reset(f.config,{7,9},revision(),1,1,f.cells,f.scratch,256));GridSnapshot out{};assert(!f.grid.snapshot(2000,out));
  } else if(!strcmp(s,"memory")) {
    Fixture f;assert(LocalGrid::requiredBytes(0,1)==0 && LocalGrid::requiredBytes(257,256)==0);
    auto c=f.config;--c.max_bytes;assert(!f.grid.reset(c,{7,8},revision(),1,2,f.cells,f.scratch,256));
    assert(!f.grid.reset(f.config,{7,8},revision(),1,2,f.cells,f.cells+1,256));
    f.add();GridSnapshot out{};out.cells=f.copy;out.capacity=255;out.grid_revision=78;auto old=out;
    assert(!f.grid.snapshot(1000,out));assert(!memcmp(&out,&old,sizeof(out)));for(auto v:f.copy) assert(v==42);
    out.cells=f.cells;out.capacity=256;assert(!f.grid.snapshot(1000,out));
  } else if(!strcmp(s,"config_reset")) {
    Fixture f;f.add();auto old=f.snap();auto r=revision();++r.config_epoch;r.active_hash.bytes[1]=4;
    auto bad=f.config;bad.resolution_m=std::numeric_limits<double>::infinity();
    assert(!f.grid.reset(bad,{7,8},r,2,2,f.cells,f.scratch,256));assert(f.grid.grid_revision_==old.grid_revision);
    assert(f.grid.reset(f.config,{7,8},r,2,2,f.cells,f.scratch,256));
    GridSnapshot out{};out.cells=f.copy;out.capacity=256;assert(!f.grid.snapshot(2000,out));
    assert(!f.grid.integrate(0,meta(2,2000),nullptr,0,{},2000));
    auto m=meta(1,3000);m.revision=r;m.generation=2;assert(f.grid.integrate(0,m,nullptr,0,{},3000));
    out=f.snap(3000);assert(out.revision.config_epoch==2 && out.odom_epoch==2 && out.grid_revision>old.grid_revision);
    for(auto v:f.copy) assert(v==-1);
  } else if(!strcmp(s,"maximum")) {
    static int8_t cells[65536],scratch[65536],copy[65536];LocalGrid grid;
    GridConfig c{.001,256,256,uint32_t(LocalGrid::requiredBytes(256,256)),60000};
    assert(grid.reset(c,{7,8},revision(),1,1,cells,scratch,65536));Ray rays[64];for(auto &r:rays) r={-1000000,-1000000,1000000,1000000,10};
    assert(grid.integrate(0,meta(),rays,64,{},1000));GridSnapshot out{};out.cells=copy;out.capacity=65536;assert(grid.snapshot(1000,out));
    printf("%zu %zu %zu\n",sizeof(LocalGrid),sizeof(LocalOdometry),LocalGrid::requiredBytes(256,256));
  } else if(!strcmp(s,"exhaustion")) {
    Fixture f;f.grid.grid_revision_=UINT64_MAX;assert(!f.grid.integrate(0,meta(),nullptr,0,{},1000));assert(!f.grid.expire(1000));
    assert(!f.grid.reset(f.config,{7,9},revision(),1,2,f.cells,f.scratch,256));
    LocalOdometry o;o.epoch_=UINT64_MAX;assert(!o.reset({7,8},revision(),1,wheels()));
    Fixture other;assert(other.grid.integrate(0,meta(UINT64_MAX),nullptr,0,{},1000));assert(!other.grid.integrate(0,meta(1,2000),nullptr,0,{},2000));
  } else if(!strcmp(s,"odom_gap") || !strcmp(s,"odom_jump") || !strcmp(s,"odom_half")) {
    LocalOdometry o;assert(o.reset({7,8},revision(),1,wheels()));assert(o.observe(enc(1,1000,0,0),1000)==OdomResult::accepted);
    auto sample=enc(2,2000,1,1);if(!strcmp(s,"odom_gap"))sample.meta.acquired_us=501001;
    if(!strcmp(s,"odom_jump"))sample.left=1001;if(!strcmp(s,"odom_half"))sample.left=INT32_MIN;
    assert(o.observe(sample,sample.meta.acquired_us)==OdomResult::gap);assert(!o.usable());
    assert(o.observe(enc(3,502000,2,2),502000)==OdomResult::rejected);protocol::Pose2 p{1,2,3};assert(!o.poseAt(1000,p));assert(p.x_m==1);
    assert(o.reset({7,8},revision(),1,wheels()));assert(!o.usable());assert(o.observe(enc(4,600000,2,2),600000)==OdomResult::accepted);assert(o.poseAt(600000,p));assert(p.x_m==0);
  } else if(!strcmp(s,"odom_history")) {
    LocalOdometry o;assert(o.reset({7,8},revision(),1,wheels()));protocol::Pose2 p{};
    for(unsigned i=1;i<=20;++i) assert(o.observe(enc(i,i*10000,i,i),i*10000)==OdomResult::accepted);
    assert(!o.poseAt(49999,p));assert(o.poseAt(55000,p));assert(fabs(p.x_m-.0045)<1e-12);
    assert(!o.poseAt(200001,p));assert(!o.poseAt(0,p));
    auto bad=enc(21,200001,21,21);++bad.meta.boot.boot_id;assert(o.observe(bad,200001)==OdomResult::rejected);assert(o.usable());
    assert(o.observe(enc(20,200001,21,21),200001)==OdomResult::rejected);assert(o.usable());
  } else if(!strcmp(s,"odom_wrap")) {
    LocalOdometry o;assert(o.reset({7,8},revision(),1,wheels()));assert(o.observe(enc(1,1000,INT32_MAX,INT32_MAX),1000)==OdomResult::accepted);
    assert(o.observe(enc(2,2000,INT32_MIN,INT32_MIN),2000)==OdomResult::accepted);protocol::Pose2 p{};assert(o.poseAt(2000,p));assert(fabs(p.x_m-.001)<1e-12);
  } else if(!strcmp(s,"odom_invalid")) {
    LocalOdometry o;auto w=wheels();w.track_m=0;assert(!o.reset({7,8},revision(),1,w));assert(!o.usable());
    assert(o.reset({7,8},revision(),1,wheels()));assert(o.observe(enc(1,1000,0,0),1000)==OdomResult::accepted);
    assert(o.observe(enc(2,2000,1,1),1999)==OdomResult::rejected);assert(o.usable());
    assert(o.observe(enc(2,2000,1,1),502001)==OdomResult::rejected);assert(o.usable());
    assert(o.observe(enc(2,999,1,1),1000)==OdomResult::rejected);assert(o.usable());
    assert(o.observe(enc(2,2000,1,1),2000)==OdomResult::accepted);
    protocol::Pose2 p{};assert(o.poseAt(1500,p));assert(fabs(p.x_m-.0005)<1e-12);
  } else if(!strcmp(s,"project_atomic")) {
    TofGeometry g{};g.rows=4;g.horizontal_sign=g.vertical_sign=1;g.horizontal_fov=g.vertical_fov=.8;g.max_range=4;g.scale=1;g.rotation[0]=g.rotation[4]=g.rotation[8]=1;
    int16_t mm[16]{};uint8_t st[16]{};Ray out[16];memset(out,42,sizeof(out));Ray before[16];memcpy(before,out,sizeof(out));size_t n=99;
    g.rotation[0]=2;assert(!project(g,mm,st,16,out,16,n));assert(n==99 && !memcmp(before,out,sizeof(out)));
    g.rotation[0]=1;assert(!project(g,mm,st,16,out,15,n));assert(n==99 && !memcmp(before,out,sizeof(out)));
    assert(!project(g,mm,st,16,reinterpret_cast<Ray*>(mm),16,n));assert(n==99);
    mm[0]=1000;st[0]=5;g.translation[0]=1000000;
    assert(!project(g,mm,st,16,out,16,n));assert(n==99&&!memcmp(before,out,sizeof(out)));g.translation[0]=0;
    mm[0]=-1;st[0]=5;mm[1]=1000;st[1]=9;assert(project(g,mm,st,16,out,16,n));assert(n==1 && out[0].occupied_increment==5);
  } else {assert(false);}
}
