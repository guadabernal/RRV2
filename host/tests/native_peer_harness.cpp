#include <chrono>
#include <fcntl.h>
static std::chrono::steady_clock::time_point clockOrigin;
static uint64_t clockBaseUs=0;static bool clockStarted=false;
uint64_t nativeMicros(){return clockStarted?clockBaseUs+uint64_t(std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now()-clockOrigin).count()):uint64_t(nowMs)*1000;}
uint64_t fakeRobot=1;
uint16_t fakeRanges[3][64]={};
extern uint8_t nativeMode(),nativeReason();
extern void nativeEncoders(int32_t,int32_t);
extern uint32_t nativeMotorDeadline();
extern uint64_t nativePermit();
static uint64_t lastMovingMs=0,stoppedAtMs=0;static uint32_t motorDeadline=0,ticks=0;
static void actuators(){
 if(control::motorPercent(true)||control::motorPercent(false)){lastMovingMs=nowMs;stoppedAtMs=0;motorDeadline=nativeMotorDeadline();}
 else if(lastMovingMs&&!stoppedAtMs)stoppedAtMs=nowMs;
}
static std::vector<uint8_t> pipeOutput;
static uint32_t pipePeak=0,outputPeak=0,blockedWrites=0;
static bool packet(uint8_t kind,const uint8_t *p,size_t n){
 const size_t capacity=kind==1?16238:kind==2?16379:16384;
 if(n>8192||pipeOutput.size()+5+n>capacity)return false;
 uint8_t header[5]={kind};fleet::put(header+1,n,4);
 pipeOutput.insert(pipeOutput.end(),header,header+5);
 if(n)pipeOutput.insert(pipeOutput.end(),p,p+n);pipePeak=std::max(pipePeak,uint32_t(pipeOutput.size()));return true;
}
static void flushPipe(){
 if(pipeOutput.empty())return;
 const auto sent=::write(1,pipeOutput.data(),pipeOutput.size());
 if(sent>0)pipeOutput.erase(pipeOutput.begin(),pipeOutput.begin()+sent);
 else if(errno==EAGAIN&&blockedWrites<UINT32_MAX)++blockedWrites;
}
static void evidence(){
 actuators();uint8_t bytes[136]={};fleet::put(bytes,nowMs,8);fleet::put(bytes+8,guard.id,8);
 fleet::put(bytes+16,bootId,8);fleet::put(bytes+24,guard.session,4);
 fleet::put(bytes+28,uint16_t(control::motorPercent(true)),2);
 fleet::put(bytes+30,uint16_t(control::motorPercent(false)),2);
 bytes[32]=nativeMode();bytes[33]=nativeReason();
 fleet::put(bytes+34,control::lifecycle::owner().epoch(),8);
 fleet::put(bytes+42,control::encoderCount(true),4);fleet::put(bytes+46,control::encoderCount(false),4);
 fleet::put(bytes+50,outgoing.bytes(),4);fleet::put(bytes+54,outgoing.records(),4);
 fleet::put(bytes+58,incoming.size(),4);bytes[62]=sock>=0;bytes[63]=policy.version();
 fleet::put(bytes+64,lastMovingMs,8);fleet::put(bytes+72,stoppedAtMs,8);
 fleet::put(bytes+80,pipeOutput.size(),4);fleet::put(bytes+84,output.size(),4);
 fleet::put(bytes+88,motorDeadline,4);fleet::put(bytes+92,ticks,4);
 fleet::put(bytes+96,observedRxSeq,4);fleet::put(bytes+100,pipePeak,4);
 fleet::put(bytes+104,outputPeak,4);fleet::put(bytes+108,blockedWrites,4);fleet::put(bytes+112,nativePermit(),8);
 fleet::put(bytes+120,clockBaseUs,8);fleet::put(bytes+128,std::chrono::duration_cast<std::chrono::nanoseconds>(clockOrigin.time_since_epoch()).count(),8);
 if(!packet(2,bytes,sizeof(bytes)))control::stopAllMotors();
}
int main(int argc,char **argv){
 assert(argc==4);fakeRobot=std::stoull(argv[1]);forcedRandom=uint32_t(std::stoul(argv[2]));
 assert(fakeRobot&&forcedRandom);fcntl(0,F_SETFL,O_NONBLOCK);fcntl(1,F_SETFL,O_NONBLOCK);
 app::setup();
 for(unsigned i=0;i<100&&!(capabilities()&fleet::IMU_SENSOR);++i){nowMs+=10;driverObservation();fake::step(2);sensors::pollImu();}
 assert(capabilities()&fleet::IMU_SENSOR);
 assert(sensors::submitUsbCommand("TAG","01234567890123456789012345678901").ok());fake::step(2);
 usb::SensorCommandReply tagReply;assert(sensors::takeUsbReply(tagReply)&&tagReply.success);
 clockOrigin=std::chrono::steady_clock::now();clockBaseUs=uint64_t(nowMs)*1000;clockStarted=true;app::loop();
 auto tick=std::chrono::steady_clock::now();const auto duration=std::stoul(argv[3]);assert(duration&&duration<=53000);
 const auto end=tick+std::chrono::milliseconds(duration);
 std::vector<uint8_t> input;input.reserve(8192);bool running=true;bool diagnostic=true;
 while(running&&std::chrono::steady_clock::now()<end){
  nowMs=uint32_t(nativeMicros()/1000);
  uint8_t bytes[4135];const auto got=::read(0,bytes,sizeof(bytes));
  if(got==0)break;
  if(got>0){if(input.size()+size_t(got)>8192)return 2;input.insert(input.end(),bytes,bytes+got);}
  else if(errno!=EAGAIN&&errno!=EINTR)return 2;
  for(unsigned count=0;count<8&&input.size()>=5;++count){
   const size_t n=fleet::get(input.data()+1,4);if(n>4130)return 2;if(input.size()<5+n)break;
   const uint8_t *body=input.data()+5;
   switch(input[0]){
    case 1:
     if(!n||incoming.size()+n>8192)return 2;
     incoming.insert(incoming.end(),body,body+n);app::loop();break;
    case 3:if(n)return 2;break;
    case 4:if(n!=2)return 2;sendLimit=fleet::get(body,2);break;
    case 5:if(n!=1||body[0]>1)return 2;parkedRead=body[0];break;
    case 6:if(n)return 2;control::stopAllMotors();running=false;break;
    case 7:
     if(n!=1||body[0]>1)return 2;
     WiFi.state=body[0]?WL_CONNECTED:WL_DISCONNECTED;app::loop();
     if(!body[0]){
      if(sock>=0)return 2;
      incoming.clear();output.clear();if(!packet(3,nullptr,0))return 2;
     }
     break;
    case 8:
     if(n!=129||body[0]>=3)return 2;
     for(unsigned i=0;i<64;++i)fakeRanges[body[0]][i]=fleet::get(body+1+2*i,2);break;
    case 9:if(n!=8)return 2;nativeEncoders(int32_t(fleet::get(body,4)),int32_t(fleet::get(body+4,4)));break;
    default:return 2;
   }
   input.erase(input.begin(),input.begin()+5+n);diagnostic=true;
  }
  const auto now=std::chrono::steady_clock::now();
  if(now>=tick){
   tick+=std::chrono::milliseconds(10);++ticks;
   fake::step(2);driverObservation();app::loop();if(fakeMotorTimer)fakeMotorTimer(nullptr);actuators();events.clear();
  }
  outputPeak=std::max(outputPeak,uint32_t(output.size()));
  if(!output.empty()&&packet(1,output.data(),output.size()))output.clear();
  if(diagnostic){evidence();diagnostic=false;}
  flushPipe();std::this_thread::sleep_for(std::chrono::milliseconds(1));
 }
 control::stopAllMotors();evidence();
 const auto flushEnd=std::min(end,std::chrono::steady_clock::now()+std::chrono::milliseconds(200));
 while(!pipeOutput.empty()&&std::chrono::steady_clock::now()<flushEnd){flushPipe();std::this_thread::sleep_for(std::chrono::milliseconds(1));}
 return 0;
}
