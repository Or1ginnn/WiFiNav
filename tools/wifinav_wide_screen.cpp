// Coarse ranking only. Never report these proposals as optimized routes.
// Geometry is sampled at <=2.5 cm on a 5 cm field. A 5 cm good arc
// separates outages here; the fine solver enforces spatial recovery.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>

namespace {
struct Metrics {
    double cost = 0., weak = 0., longest = 0.;
};

Metrics replay(const double *a, int pa, const double *b, int pb,
               int begin, int end, const double *length) {
    Metrics r;
    double tail = 0., good = 0.;
    bool second = b && b[begin]+pb > a[begin]+pa;
    for (int i=begin; i<end; ++i) {
        double db = a[i]+pa;
        if (b) {
            const double alt = b[i]+pb;
            if (second && db-alt>=3.) second = false;
            else if (!second && alt-db>=3.) second = true;
            if (second) db = alt;
        }
        const double d = length[i];
        r.cost += d;
        if (db < -75.) {
            r.cost += d*(1.+std::min(1.,(-75.-db)*.1));
            r.weak += d;
            tail += good+d;
            good = 0.;
            r.longest = std::max(r.longest,tail);
        } else if (tail) {
            good += d;
            if (good >= .05-1e-10) tail = good = 0.;
        }
    }
    return r;
}

// A strong proposal requires the lowest-cost feasible path in the pool
// to pass both thresholds. Weak proposals break ties and guide exploration.
// Do not sum weak proposals as if they were additional effective tasks.
double rank(const double *a, int pa, const double *b, int pb, int paths,
            const int32_t *off, const double *length, const double *gap,
            const uint8_t *masked) {
    const auto base = replay(a,pa,b,pb,0,off[1],length);
    if (base.weak<.30 || masked[0]) return 0.;
    const bool rescue = base.longest > 2.+1e-9;
    const double cap = std::min(2.,base.longest);
    double cheapest = rescue ? std::numeric_limits<double>::infinity() : base.cost;
    double best = 0., other = .05+.10*std::min(1.,base.weak);
    for (int i=1; i<paths; ++i) {
        const auto alt = replay(a,pa,b,pb,off[i],off[i+1],length);
        if (alt.longest>cap+1e-9) {
            if (!masked[i] && gap[i]>=.20 && alt.longest<cap+.15 && rescue)
                other = std::max(other,.44);
            continue;
        }
        const double saved = base.weak-alt.weak;
        const double better = base.cost-alt.cost;
        double s = 0.;
        if (!masked[i]) {
            if (gap[i]>=.20 && (rescue || saved>=.5) && (rescue || better>1e-7)) {
                // Margin terms saturate, so one task cannot outweigh several.
                s = 1.+.10*rescue+.10*std::clamp((gap[i]-.2)/.3,0.,1.)
                   +.06*std::clamp((cap-alt.longest)/.25,0.,1.)
                   +.06*std::clamp(better/.5,0.,1.)
                   +.06*std::clamp((saved-.5)/.5,0.,1.);
                other = std::max(other,.65+.5*(s-1.));
            } else if (gap[i]>=.15 && (rescue || (saved>=.36 && better>-.08))) {
                other = std::max(other,.50);
            } else if (gap[i]>=.15 && saved>.15) {
                other = std::max(other,.20+.2*std::min(1.,saved));
            }
        }
        if (alt.cost<cheapest-1.e-7) {
            cheapest = alt.cost;
            best = s;
        }
    }
    return std::max(best,other);
}
}

extern "C" void wide_screen(int layouts, int paths, const int32_t *codes,
                            const double *gains, const int32_t *off, const double *length,
                            const double *gap, const uint8_t *masked, double *scores) {
    const int64_t n = off[paths];
    for (int k=0; k<layouts; ++k) {
        const auto *c = codes+4*k;
        scores[k] = rank(gains+c[0]*n,c[1],c[2]<0?nullptr:gains+c[2]*n,c[3],
                         paths,off,length,gap,masked);
    }
}
