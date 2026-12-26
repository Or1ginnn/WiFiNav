// Diagnostic Embree backend for the same 192 Fibonacci probes as counts().
// Compile without fast-math or fused multiply-add. Geometry stays double up to
// the final RTCRay8 packing, matching the reference Python + Mitsuba conversion.
#include <embree3/rtcore.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <vector>
#include <stdexcept>

namespace {
using namespace mitsuba;
struct Scene {
    RTCDevice device;
    RTCScene scene;
    std::vector<uint8_t> tags;
    Scene(const float* v,int nv,const uint32_t* f,int nf,const uint8_t* t,int robust):
       device(rtcNewDevice("threads=1")),scene(rtcNewScene(device)),tags(t,t+nf) {
        if (robust) rtcSetSceneFlags(scene,RTC_SCENE_FLAG_ROBUST);
        RTCGeometry g=rtcNewGeometry(device,RTC_GEOMETRY_TYPE_TRIANGLE);
        auto verts=rtcSetNewGeometryBuffer(g,RTC_BUFFER_TYPE_VERTEX,0,RTC_FORMAT_FLOAT3,12,nv);
        auto faces=rtcSetNewGeometryBuffer(g,RTC_BUFFER_TYPE_INDEX,0,RTC_FORMAT_UINT3,12,nf);
        std::memcpy(verts,v,nv*12);
        std::memcpy(faces,f,nf*12);
        rtcCommitGeometry(g);
        rtcAttachGeometry(scene,g);
        rtcReleaseGeometry(g);
        rtcCommitScene(scene);
    }
    ~Scene() {rtcReleaseScene(scene);rtcReleaseDevice(device);}
};
struct Vec {double x,y,z;};
inline Vec operator+(const Vec &a,const Vec &b) {return {a.x+b.x,a.y+b.y,a.z+b.z};}
inline Vec operator-(const Vec &a,const Vec &b) {return {a.x-b.x,a.y-b.y,a.z-b.z};}
inline Vec operator*(const Vec &a,double b) {return {a.x*b,a.y*b,a.z*b};}
inline Vec operator/(const Vec &a,double b) {return {a.x/b,a.y/b,a.z/b};}
inline double norm(const Vec &a) {return std::sqrt(a.x*a.x+a.y*a.y+a.z*a.z);}
inline Vec cross(const Vec &a,const Vec &b) {
    return {a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x};
}

constexpr double eps=.0001;
constexpr double INF=std::numeric_limits<double>::infinity();

int measure(const Scene &s,Vec tx,Vec rx,double wave,const double *disk,int probes,int32_t *total) {
    const auto diff=rx-tx;
    double dist=norm(diff);
    if (!(dist>0.)) return 1;
    Vec along=diff/dist, a=cross(along,{0.,0.,1.});
    if (norm(a)<1.e-7) a=cross(along,{1.,0.,0.});
    a=a/norm(a);
    const Vec b=cross(along,a);
    const double scale=std::sqrt(wave*dist);
    RTCIntersectContext ctx;
    rtcInitIntersectContext(&ctx);
    ctx.flags=RTC_INTERSECT_CONTEXT_FLAG_INCOHERENT;
    for (int p=0;p<probes;p+=8) {
        Vec shift[8],start[8],end[8],unit[8];
        double prev[8],cumulative[8]={},step[8],lengths[8];
        int last[8];
        alignas(32) int valid[8];
        alignas(32) RTCRayHit8 rh{};
        for (int i=0;i<8;++i) {
            shift[i]=(a*disk[2*(p+i)]+b*disk[2*(p+i)+1])*scale;
            start[i]=tx;
            prev[i]=-INF;
            last[i]=3;
            rh.ray.mask[i]=0xffffffffu;
        }
        for (double t : {.2,.5,.8,1.}) {
            const double width=std::sqrt(t*(1.-t));
            const Vec center=tx+diff*t;
            for (int i=0;i<8;++i) {
                end[i]=center+shift[i]*width;
                const auto delta=end[i]-start[i];
                lengths[i]=norm(delta);
                unit[i]=delta/lengths[i];
                rh.ray.dir_x[i]=float(unit[i].x);
                rh.ray.dir_y[i]=float(unit[i].y);
                rh.ray.dir_z[i]=float(unit[i].z);
                step[i]=t==.2?eps:0.;
                valid[i]=-1;
            }
            for (int iter=0;;++iter) {
                if (iter>=64) return 2;
                for (int i=0;i<8;++i) {
                    Vec o=start[i]+unit[i]*step[i];
                    rh.ray.org_x[i]=float(o.x);
                    rh.ray.org_y[i]=float(o.y);
                    rh.ray.org_z[i]=float(o.z);
                    rh.ray.tfar[i]=float(lengths[i]-step[i]);
                    rh.hit.geomID[i]=RTC_INVALID_GEOMETRY_ID;
                }
                rtcIntersect8(valid,s.scene,&ctx,&rh);
                bool active=false;
                for (int i=0;i<8;++i) {
                    if (!valid[i] || rh.hit.geomID[i]==RTC_INVALID_GEOMETRY_ID) {
                        valid[i]=0;
                        continue;
                    }
                    step[i]+=double(rh.ray.tfar[i]);
                    const double d=cumulative[i]+step[i];
                    const int tag=s.tags[rh.hit.primID[i]];
                    if (d-prev[i]>.20) {
                        total[tag]++;
                        last[i]=tag;
                    } else if (tag<last[i]) {
                        total[last[i]]--;
                        total[tag]++;
                        last[i]=tag;
                    }
                    prev[i]=d;
                    step[i]+=eps;
                    if (step[i]<lengths[i]) active=true;
                    else valid[i]=0;
                }
                if (!active) break;
            }
            for (int i=0;i<8;++i) {
                cumulative[i]+=lengths[i];
                start[i]=end[i];
            }
        }
    }
    return 0;
}
}

extern "C" Scene* build(const float* v,int nv,const uint32_t* f,int nf,const uint8_t* t,int robust) {
    try {
        Scene* s = new Scene(v,nv,f,nf,t,robust);
        if (rtcGetDeviceError(s->device)!=RTC_ERROR_NONE) {delete s; return nullptr;}
        return s;
    } catch (...) {return nullptr;}
}

extern "C" int run_batch(const Scene *s,const Vec *tx,const Vec *rx,int n,double wave,
                       const double *disk,int probes,int32_t *total,int threads) {
    if (probes<=0 || probes%8 || n<=0 || threads<=0) return 1;
    int err=0;
    #pragma omp parallel for num_threads(threads) schedule(static) reduction(max:err)
    for(int i=0;i<n;++i) {
        err=std::max(err,measure(*s,*tx,rx[i],wave,disk,probes,total+3*i));
    }
    return err;
}
extern "C" void destroy(Scene *s) {delete s;}
