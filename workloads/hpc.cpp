#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <vector>
#include <omp.h>
extern "C" {void hpc_begin_(); int hpc_record(int);}
using V=std::vector<double>;
static void force(const V&x,const V&y,const V&z,V&ax,V&ay,V&az){
 int n=x.size(); const double m=1.0/n;
 #pragma omp parallel for schedule(static)
 for(int i=0;i<n;i++) {double a=0,b=0,c=0;const double xi=x[i],yi=y[i],zi=z[i];
  #pragma omp simd reduction(+:a,b,c)
  for(int j=0;j<n;j++){double dx=x[j]-xi,dy=y[j]-yi,dz=z[j]-zi;double r2=dx*dx+dy*dy+dz*dz+1e-4;double s=m/(r2*std::sqrt(r2));a+=dx*s;b+=dy*s;c+=dz*s;}
  ax[i]=a;ay[i]=b;az[i]=c;
 }
}
static int nbody(int n,int maxsteps){
 V x(n),y(n),z(n),vx(n),vy(n),vz(n),ax(n),ay(n),az(n);std::mt19937_64 gen(20261212);std::uniform_real_distribution<double> u(-1,1);
 for(int i=0;i<n;i++){x[i]=u(gen);y[i]=u(gen);z[i]=u(gen);}
 force(x,y,z,ax,ay,az); const double dt=1e-3;
 for(int step=1;step<=maxsteps;step++){
  hpc_begin_();
  #pragma omp parallel for schedule(static)
  for(int i=0;i<n;i++){vx[i]+=.5*dt*ax[i];vy[i]+=.5*dt*ay[i];vz[i]+=.5*dt*az[i];x[i]+=dt*vx[i];y[i]+=dt*vy[i];z[i]+=dt*vz[i];}
  force(x,y,z,ax,ay,az);
  #pragma omp parallel for schedule(static)
  for(int i=0;i<n;i++){vx[i]+=.5*dt*ax[i];vy[i]+=.5*dt*ay[i];vz[i]+=.5*dt*az[i];}
  if(hpc_record(step)) break;
 }
 double checksum=0;for(int i=0;i<n;i++){if(!std::isfinite(x[i])||!std::isfinite(y[i])||!std::isfinite(z[i])||!std::isfinite(vx[i])||!std::isfinite(vy[i])||!std::isfinite(vz[i]))return 2;checksum+=x[i]+y[i]+z[i];}printf("HPC_CHECK finite checksum=%.17g\n",checksum);return 0;
}
static int jacobi(int n,int maxsteps){
 size_t nn=(size_t)n*n; V a(nn,0),b(nn,0);
 for(int i=0;i<n;i++){a[i]=b[i]=1;}
 for(int step=1;step<=maxsteps;step++){
  hpc_begin_();
  #pragma omp parallel for schedule(static)
  for(int i=1;i<n-1;i++){
   #pragma omp simd
   for(int j=1;j<n-1;j++){size_t k=(size_t)i*n+j;b[k]=.25*(a[k-n]+a[k+n]+a[k-1]+a[k+1]);}
  }
  a.swap(b);if(hpc_record(step))break;
 }
 double s=0;for(double v:a){if(!std::isfinite(v)||v<0||v>1)return 2;s+=v;}printf("HPC_CHECK bounded checksum=%.17g\n",s);return 0;
}
int main(int argc,char**argv){if(argc!=4)return 2;int n=std::atoi(argv[2]),steps=std::atoi(argv[3]);if(n<2||steps<1)return 2;omp_set_dynamic(0);int observed=0;
 #pragma omp parallel
 { 
  #pragma omp single
  observed=omp_get_num_threads();
 }
 printf("HPC_THREADS %d\n",observed);if(observed!=omp_get_max_threads())return 2;
 if(!strcmp(argv[1],"nbody"))return nbody(n,steps);
 if(!strcmp(argv[1],"jacobi"))return jacobi(n,steps);
 return 2;}
