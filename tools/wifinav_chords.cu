// Double precision nearest-site intervals. One thread per short edge.
// Compile without contraction so the host reference and device agree.
#include <cmath>
#ifdef __CUDACC__
#include <cuda_runtime.h>
#define HD __host__ __device__
#else
#define HD
#endif
constexpr int K=32;
struct Line {double m,c; int id;};
HD static bool before(Line a,Line b){
    if(a.m!=b.m) return a.m>b.m;
    if(a.c!=b.c) return a.c<b.c;
    return a.id<b.id;
}
HD static int intersect(const double* segment, const double* sites,
                        const int* ids,int n,int* answer,double* width){
    if(n>K) return -1;
    const double x=segment[0],z=segment[1],dx=segment[2]-x,dz=segment[3]-z;
    Line lines[K];
    double starts[K];
    for(int i=0;i<n;++i){
        int k=ids[i];
        double a=x-sites[2*k],b=z-sites[2*k+1];
        Line v={2*(a*dx+b*dz),a*a+b*b,k};
        int j=i;
        while(j && before(v,lines[j-1])){lines[j]=lines[j-1]; --j;}
        lines[j]=v;
    }
    int h=0;
    for(int i=0;i<n;++i){
        Line line=lines[i];
        if(h && line.m==lines[h-1].m) continue;
        double t=0;
        while(h){
            t=(lines[h-1].c-line.c)/(line.m-lines[h-1].m);
            if(t>starts[h-1]) break;
            --h;
        }
        starts[h]=h?t:-INFINITY;
        lines[h++]=line;
    }
    int count=0;
    for(int j=0;j<h;++j){
        double end=j+1<h?starts[j+1]:1.;
        double w=fmin(1.,end)-fmax(0.,starts[j]);
        if(w>0.){answer[count]=lines[j].id;width[count++]=w;}
    }
    return count;
}
extern "C" int host_intervals(int n,int,const double* seg,const double* sites,
        const int* offset,const int* ids,int* count,int* answer,double* widths){
    for(int i=0;i<n;++i) count[i]=intersect(seg+4*i,sites,ids+offset[i],
        offset[i+1]-offset[i],answer+K*i,widths+K*i);
    return 0;
}
#ifdef __CUDACC__
__global__ void run(int n,const double* seg,const double* sites,const int* offset,
                     const int* ids,int* count,int* answer,double* widths){
    int i=blockIdx.x*blockDim.x+threadIdx.x;
    if(i<n) count[i]=intersect(seg+4*i,sites,ids+offset[i],
        offset[i+1]-offset[i],answer+K*i,widths+K*i);
}
template<typename T> struct Device {
    T* p=nullptr;
    void allocate(size_t n,const T* src=nullptr){
        cudaError_t err=cudaMalloc(&p,n*sizeof(T));
        if(err!=cudaSuccess) throw err;
        if(src && (err=cudaMemcpy(p,src,n*sizeof(T),cudaMemcpyHostToDevice))!=cudaSuccess) throw err;
    }
    void copy(T* dst,size_t n){
        cudaError_t err=cudaMemcpy(dst,p,n*sizeof(T),cudaMemcpyDeviceToHost);
        if(err!=cudaSuccess) throw err;
    }
    ~Device(){if(p) cudaFree(p);}
};
extern "C" int device_intervals(int n,int ns,const double* seg,const double* sites,
        const int* offset,const int* ids,int* count,int* answer,double* widths){
    try{
        Device<double> s,p,w;
        Device<int> o,j,c,a;
        s.allocate(4*n,seg);p.allocate(2*ns,sites);o.allocate(n+1,offset);j.allocate(offset[n],ids);
        c.allocate(n);a.allocate(n*K);w.allocate(n*K);
        run<<<(n+127)/128,128>>>(n,s.p,p.p,o.p,j.p,c.p,a.p,w.p);
        cudaError_t err=cudaGetLastError();
        if(err!=cudaSuccess) return int(err);
        c.copy(count,n);a.copy(answer,n*K);w.copy(widths,n*K);
        return 0;
    }catch(cudaError_t err){return int(err);}
}
#endif
