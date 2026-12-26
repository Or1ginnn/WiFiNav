// GPU broad phase only. Build against nvaara/NimbusRT vct 689e721a:
// nvcc -std=c++17 -arch=sm_89 --shared -Xcompiler=-fPIC \
//   -I$VCT/Dependencies/glm -I$VCT/_C/VCT/VCT-Common/VCT \
//   tools/wifinav_vct_kernel.cu -o vct_kernel.so
#include <cuda_runtime.h>
#include <Intersection.hpp>

namespace {
__global__ void test_cones(const float3* endpoints, const float3* centers,
                           int n_centers, float radius, unsigned char* keep) {
    // Both arrays are relative to the image source. The sphere surrounding
    // a voxel subtends a cone. Any true bounce in the voxel must lie inside.
    const float3 q = endpoints[blockIdx.x];
    const glm::vec3 target(q.x, q.y, q.z);
    const float target_length = glm::length(target);
    bool valid = false;
    for (int j = threadIdx.x; j < n_centers; j += blockDim.x) {
        const float3 p = centers[j];
        const glm::vec3 center(p.x, p.y, p.z);
        const float d = glm::length(center);
        // Never reject a near-field cell enclosing the apex. Inflate by a
        // small relative FP32 margin; exact plane checks follow in FP64.
        const float r = radius + 2e-5f * (1.f + d + target_length);
        if (d <= r) {
            valid = true;
            break;
        }
        if (target_length + r < d) continue;
        const float sine = r / d;
        const float cosine = sqrtf(fmaxf(0.f, 1.f - sine * sine));
        const Cone cone(glm::vec3(0.f), center / d, cosine, sine);
        if (cone.Intersect(target)) {
            valid = true;
            break;
        }
    }
    const int hit = __syncthreads_or(valid);
    if (threadIdx.x == 0) keep[blockIdx.x] = hit != 0;
}
} // namespace

// The caller supplies contiguous float32 [n, 3] data and a uint8 [n] mask.
extern "C" int vct_screen(const float3* endpoints, int n, const float3* centers,
                          int m, float radius, unsigned char* keep) {
    if (n == 0) return cudaSuccess;
    if (n < 0 || m <= 0 || !(radius > 0.f)) return cudaErrorInvalidValue;
    const size_t nb = size_t(n) * sizeof(float3), mb = size_t(m) * sizeof(float3);
    float3* buf = nullptr;
    cudaError_t error = cudaMalloc(&buf, nb + mb + n);
    if (error != cudaSuccess) return error;
    auto* mask = reinterpret_cast<unsigned char*>(buf + n + m);
    error = cudaMemcpy(buf, endpoints, nb, cudaMemcpyHostToDevice);
    if (error == cudaSuccess) error = cudaMemcpy(buf+n, centers, mb, cudaMemcpyHostToDevice);
    if (error == cudaSuccess) {
        test_cones<<<n, 128>>>(buf, buf+n, m, radius, mask);
        error = cudaGetLastError();
    }
    if (error == cudaSuccess) error = cudaMemcpy(keep, mask, n, cudaMemcpyDeviceToHost);
    const cudaError_t release = cudaFree(buf);
    return error == cudaSuccess ? release : error;
}
