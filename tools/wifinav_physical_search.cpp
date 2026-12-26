// Directed A* on (navigation vertex, serving AP, recovery state).
// The first two relaxations may prove optimality only after exact replay.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <limits>
#include <queue>
#include <stdexcept>
#include <utility>
#include <vector>

namespace {
using namespace std;
using Id = int32_t;
using XY = array<double,2>;
using Item = pair<double, Id>;
using Queue = priority_queue<Item, vector<Item>, greater<Item>>;
constexpr double INF = numeric_limits<double>::infinity();
constexpr double EPS = 1.e-9;
constexpr double RESET = .05-1.e-10;
constexpr double COS = -.00017453292431348675; // cos(90.01 degrees)
struct Arc { Id target, edge; };
struct Field {
    array<double,3> price;
    array<int8_t,4> next;
};
struct Label {
    double cost, tail;
    Id u, ap, parent, next, gap;
    bool dead;
    uint64_t visited;
    Id pending;
};
using Gap = vector<XY>;
bool recovered(const Gap &g) {
    const auto &p=g.back();
    for (const auto &a:g)
        if (hypot(p[0]-a[0],p[1]-a[1])>=RESET) return true;
    double total=0.;
    for (int i=int(g.size())-1;i>0;--i) {
        double dx=g[i][0]-g[i-1][0],dy=g[i][1]-g[i-1][1],d=hypot(dx,dy);
        if (d<=1.e-10) continue;
        for (int j=i+1;j<int(g.size());++j) {
            double x=g[j][0]-g[j-1][0],y=g[j][1]-g[j-1][1],w=hypot(x,y);
            if (w>1.e-10 && dx/d*(x/w)+dy/d*(y/w)<COS) return false;
        }
        total+=d;
        if (total>=RESET) return true;
    }
    return false;
}
struct Engine {
    const double *points,*dist,*gain;
    const Id *cells;
    const int64_t *cuts;
    Id n, ngrid, start, goal;
    vector<Id> ptr,head;
    vector<Arc> arcs;
    vector<double> length,lower,needed,relaxed;
    vector<Field> fields;
    vector<uint8_t> blocked;
    vector<Label> labels;
    vector<Gap> gaps;
    const uint64_t *flags=nullptr;
    Engine(Id count,Id m,Id grid,Id src,Id dst,const double *p,const Id *edges,
           const int64_t *off,const Id *id,const double *d,const double *g):
        points(p),dist(d),gain(g),cells(id),cuts(off),n(count),ngrid(grid),start(src),goal(dst),
        ptr(n+1),head(n),arcs(2*m),length(m),lower(n,INF),fields(grid),blocked(m) {
        for(Id i=0;i<m;++i) {
            auto a=edges[2*i],b=edges[2*i+1];
            if (a<0 || a>=b || b>=n || off[i]>=off[i+1]) throw runtime_error("edge");
            ++ptr[a+1]; ++ptr[b+1];
            for (auto k=off[i];k<off[i+1];++k) {
                if (cells[k]<0 || cells[k]>=grid || !(dist[k]>0)) throw runtime_error("cut");
                length[i]+=dist[k];
            }
        }
        for (Id i=0;i<n;++i) ptr[i+1]+=ptr[i];
        auto loc=ptr;
        for (Id i=0;i<m;++i) {
            auto a=edges[2*i],b=edges[2*i+1];
            arcs[loc[a]++]={b,i}; arcs[loc[b]++]={a,i};
        }
        // Edge removal only increases the distance. This bound stays admissible.
        Queue q;
        lower[goal]=0.;
        q.push({0.,goal});
        while(!q.empty()) {
            auto [v,u]=q.top();q.pop();
            if(v>lower[u]) continue;
            for(Id i=ptr[u];i<ptr[u+1];++i) {
                auto [b,e]=arcs[i];
                double w=v+length[e];
                if(w<lower[b]) {lower[b]=w;q.push({w,b});}
            }
        }
    }
    void configure(const double *powers) {
        for(Id k=0;k<ngrid;++k) {
            double db[3];
            int best=0;
            auto &r=fields[k];
            for(int a=0;a<3;++a) {
                db[a]=powers[a]==0.? -INF:gain[a*ngrid+k]+powers[a];
                if(db[a]>db[best]) best=a;
                r.price[a]=(db[a]>=-75.)?1.:2.+min(1.,(-75.-db[a])/10.);
            }
            r.next[3]=best;
            for (int a=0;a<3;++a) r.next[a]=(db[best]-db[a]>=3.)?best:a;
        }
    }
    // Lower bound on tail from the goal until the first potentially good
    // interval. A best-at-every-cell receiver relaxes any hysteretic policy.
    bool endpoint(Id source,Id destination,double cap) const {
        vector<double> best(n,INF);
        Queue q;
        best[source]=0.; q.push({0.,source});
        while(!q.empty()) {
            auto [v,u]=q.top(); q.pop();
            if(v>best[u]) continue;
            if(u==destination) return true;
            for(Id j=ptr[u];j<ptr[u+1];++j) {
                auto [b,e]=arcs[j];
                if(blocked[e]) continue;
                const bool forward=u<b;
                double w=v;
                for(auto k=cuts[e];k<cuts[e+1];++k) {
                    auto z=forward?k:cuts[e+1]-1-(k-cuts[e]);
                    auto &f=fields[cells[z]];
                    if(f.price[f.next[3]]==1.) return true;
                    w+=dist[z]; if(w>cap+EPS) break;
                }
                if(w<=cap+EPS && w<best[b]) {best[b]=w;q.push({w,b});}
            }
        }
        return false;
    }
    // Reverse optimistic propagation. Any AP can serve a given cell and any
    // good interval can reset the weak length instantly. Track the smallest
    // weak suffix, re-queuing on improvement (a reset can decrease the key).
    // These paths include every legal continuation of the forward search.
    bool bounds(double cap) {
        needed.assign(n,INF); relaxed.assign(n,INF);
        Queue q;
        needed[goal]=0.;q.push({0.,goal});
        while(!q.empty()) {
            auto [v,u]=q.top();q.pop();
            if(v>needed[u]) continue;
            for(Id i=ptr[u];i<ptr[u+1];++i) {
                auto [b,e]=arcs[i];
                if(blocked[e] || needed[b]==0.) continue;
                double w=v;
                for(auto k=cuts[e];k<cuts[e+1];++k) {
                    auto z=u<b?k:cuts[e+1]-1-(k-cuts[e]);
                    auto &f=fields[cells[z]];
                    if(f.price[f.next[3]]==1.) w=0.;
                    else w+=dist[z];
                    if(w>cap+EPS) break;
                }
                if(w<=cap+EPS && w<needed[b]) {needed[b]=w;q.push({w,b});}
            }
        }
        if(!isfinite(needed[start])) return false;
        relaxed[goal]=0.; q.push({0.,goal});
        while(!q.empty()) {
            auto [v,u]=q.top(); q.pop();
            if(v>relaxed[u]) continue;
            for(Id i=ptr[u];i<ptr[u+1];++i) {
                auto [b,e]=arcs[i];
                if(blocked[e] || !isfinite(needed[b]) || v+length[e]>=relaxed[b]) continue;
                double w=v;
                for(auto k=cuts[e];k<cuts[e+1];++k) {
                    auto &f=fields[cells[k]];
                    w+=dist[k]*f.price[f.next[3]];
                }
                if(w<relaxed[b]) {relaxed[b]=w;q.push({w,b});}
            }
        }
        return true;
    }
    XY at(Id u) const { return {points[3*u],points[3*u+2]}; }
    // mode 0 ignores the cap, 1 resets on any strong part, 2 uses recovery v2.
    bool advance(Id u,Id b,Id e,int mode,double cap,Id &ap,double &price,double &tail,Gap &gap) const {
        double pos=0.;
        XY a=at(u),dest=at(b),x=a;
        for(auto k=cuts[e];k<cuts[e+1];++k) {
            auto z=u<b?k:cuts[e+1]-1-(k-cuts[e]);
            double d=dist[z];
            const auto &f=fields[cells[z]];
            ap=f.next[ap]; double w=f.price[ap];
            price+=w*d;
            if(mode==0) continue;
            pos+=d;
            if(w>1.) {
                tail+=d; gap.clear();
                if(tail>cap+EPS) return false;
            } else if(mode==1) tail=0.;
            if(mode!=2) continue;
            XY y=dest;
            if(k+1!=cuts[e+1]) {
                double t=pos/length[e];
                y={a[0]+(dest[0]-a[0])*t,a[1]+(dest[1]-a[1])*t};
            }
            if(w==1. && tail>0.) {
                if(gap.empty()) gap.push_back(x);
                gap.push_back(y);
                if(recovered(gap)) {gap.clear();tail=0.;}
                else tail+=d;
            }
            x=y;
        }
        return true;
    }
    bool replay(Id id,double cap) const {
        vector<Id> path;
        for(;id>=0;id=labels[id].parent) path.push_back(labels[id].u);
        Id ap=3; double price=0.,tail=0.; Gap gap;
        for(int j=int(path.size())-1;j>0;--j) {
            auto a=path[j],b=path[j-1];
            Id i=ptr[a];
            while(i<ptr[a+1] && arcs[i].target!=b) ++i;
            if(i==ptr[a+1] || !advance(a,b,arcs[i].edge,2,cap,ap,price,tail,gap)) return false;
        }
        return true;
    }
    int search(int mode,double cap,double bound,int budget,Id *out,double *stats) {
        const auto &estimate=mode ? relaxed : lower;
        fill(head.begin(),head.end(),-1);
        labels.clear(); gaps.clear();gaps.emplace_back();
        labels.push_back({0.,0.,start,3,-1,-1,0,false,flags?flags[start]:0,0}); head[start]=0;
        Queue q; q.push({estimate[start],0});
        Gap rest;
        while(!q.empty()) {
            auto [f,idx]=q.top(); q.pop();
            auto cur=labels[idx];
            if(cur.dead) continue;
            if(f>=bound) return -3;
            if(cur.u==goal) {
                if(mode<2 && !replay(idx,cap)) return -1;
                stats[0]=cur.cost;
                Id len=0;
                for(auto j=idx;j>=0;j=labels[j].parent) {
                    if(len>=n) return -4;
                    out[len++]=labels[j].u;
                }
                reverse(out,out+len);
                return len;
            }
            auto a=cur.u;
            for(Id j=ptr[a];j<ptr[a+1];++j) {
                auto [b,e]=arcs[j];
                if(blocked[e] || b==start || cur.cost+length[e]+estimate[b]>=bound) continue;
                if(flags && (cur.visited & flags[b])) continue;
                auto visited=cur.visited | (flags?flags[b]:0);
                Id ap=cur.ap;
                double cost=cur.cost,tail=cur.tail;
                rest=gaps[cur.gap];
                if(!advance(a,b,e,mode,cap,ap,cost,tail,rest) || cost+estimate[b]>=bound) continue;
                if(mode && needed[b]>0. && tail+needed[b]>cap+EPS) continue;
                // A pending good run has diameter below 5 cm. Unchecked
                // repeated vertices here would create arbitrarily long
                // histories without ever reaching the recovery criterion.
                // Forbid just those repeats, as in wifinav_recovery.search.
                Id chain=rest.empty()?0:1;
                bool skip=false;
                if(chain && cur.pending && rest.size()==gaps[cur.gap].size()+size_t(cuts[e+1]-cuts[e])) {
                    Id z=idx;
                    for(int k=0;k<cur.pending;++k,z=labels[z].parent)
                        if(labels[z].u==b) {skip=true; break;}
                    if(skip) continue;
                    chain+=cur.pending;
                }
                for(Id i=head[b];i>=0;i=labels[i].next) {
                    const auto &old=labels[i];
                    if(old.dead || old.ap!=ap) continue;
                    if(!(old.visited & ~visited) && old.cost<=cost && old.tail<=tail && (old.tail==0. || gaps[old.gap]==rest)) {
                        skip=true;break;
                    }
                }
                if(skip) continue;
                Id *link=&head[b];
                while(*link>=0) {
                    auto &old=labels[*link];
                    if(old.ap==ap && !(visited & ~old.visited) && cost<=old.cost && tail<=old.tail && (tail==0. || gaps[old.gap]==rest)) {
                        old.dead=true; *link=old.next;
                    } else link=&old.next;
                }
                if(int(labels.size())>=budget) return -2;
                Id gap=0;
                if(!rest.empty()) {gap=Id(gaps.size());gaps.push_back(rest);}
                Id id=Id(labels.size());
                labels.push_back({cost,tail,b,ap,idx,head[b],gap,false,visited,chain});head[b]=id;
                q.push({cost+estimate[b],id});
            }
        }
        return isfinite(bound)?-3:0;
    }
    int solve(const double *power,double cap,double bound,int budget,Id *out,double *stats) {
        configure(power);
        if(!isfinite(bound) && (!endpoint(start,goal,cap)||!endpoint(goal,start,cap))) {
            stats[1]=-1;return 0;
        }
        for(int m=0;m<3;++m) {
            stats[1]=m;
            if(m==1 && !bounds(cap)) return isfinite(bound)?-3:0;
            auto result=search(m,cap,bound,budget,out,stats);
            stats[2]+=labels.size();
            if(result!=-1) return result;
        }
        return -5;
    }
};
}
extern "C" {
void *make_graph(int n,int m,int grid,int src,int dst,const double *p,const int32_t *e,
                 const int64_t *off,const int32_t *id,const double *d,const double *g) {
    try {return new Engine(n,m,grid,src,dst,p,e,off,id,d,g);} catch(...) {return nullptr;}
}
void delete_graph(void *x) {delete static_cast<Engine*>(x);}
void block_edge(void *x,int i) {static_cast<Engine*>(x)->blocked.at(i)=1;}
int solve_path(void *x,const double *power,double cap,double bound,int budget,int32_t *out,
               double *stats,const uint64_t *flags) {
    static_cast<Engine*>(x)->flags=flags;
    try {return static_cast<Engine*>(x)->solve(power,cap,bound,budget,out,stats);}
    catch(...) {return -5;}
}
}
