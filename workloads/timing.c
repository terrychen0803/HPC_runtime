#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>
#include <inttypes.h>
static uint64_t t0=0, deadline=0;
static FILE *logfile=NULL;
uint64_t hpc_now(void){struct timespec t; if(clock_gettime(CLOCK_MONOTONIC,&t)) abort(); return (uint64_t)t.tv_sec*1000000000ull+t.tv_nsec;}
void hpc_begin_(void){
 if(!logfile){const char *p=getenv("HPC_ITER_LOG");const char *d=getenv("HPC_DEADLINE_NS");if(!p||!d) abort(); deadline=strtoull(d,NULL,10);logfile=fopen(p,"w");if(!logfile) abort();fprintf(logfile,"iteration_id,start_monotonic_ns,end_monotonic_ns,duration_ns,warmup_flag\n");}
 t0=hpc_now();
}
int hpc_record(int step){uint64_t t1=hpc_now();if(fprintf(logfile,"%d,%" PRIu64 ",%" PRIu64 ",%" PRIu64 ",%d\n",step,t0,t1,t1-t0,step<=3)<0||fflush(logfile)) abort();return t1>=deadline;}
void hpc_end_(int *step){if(hpc_record(*step)){puts("HPC_DEADLINE_REACHED");fflush(stdout);exit(0);}}
