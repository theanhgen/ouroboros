/* Two-write WOM codes, known write number, arbitrary second-write table.
   Colour all 2^n words with q colours so that as many first-write words x as possible
   see every colour among the words containing x. Simulated annealing on the colouring.
   Portable C99, one thread.
   usage: wom2 n q seed seconds T0 T1 [stop_at] [sat] [start file: 2^n colours]
   prints "BEST count" and the colouring */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include <time.h>
static uint64_t s[2];
static inline uint64_t rnd(void){uint64_t a=s[0],b=s[1];s[0]=b;a^=a<<23;s[1]=a^b^(a>>17)^(b>>26);return s[1]+b;}
static inline double u01(void){return (rnd()>>11)*(1.0/9007199254740992.0);}
int main(int c,char**v){
  if(c<7)return 1;
  int n=atoi(v[1]),q=atoi(v[2]);uint64_t seed=strtoull(v[3],0,10);double sec=atof(v[4]),T0=atof(v[5]),T1=atof(v[6]);
  int stop=c>7?atoi(v[7]):1<<30;double sat=c>8?atof(v[8]):1.5;
  s[0]=seed*0x9E3779B97F4A7C15ull+1;s[1]=seed^0xD1B54A32D192ED03ull;for(int i=0;i<20;i++)rnd();
  int N=1<<n,wmax=n;while(wmax>0&&(1<<(n-wmax))<q)wmax--;
  uint16_t*cnt=calloc((size_t)N*q,2);int*miss=malloc(4*N);int*D=malloc(4*N),*B=malloc(4*N);
  int*off=malloc(4*(N+1));size_t tot=0;for(int y=0;y<N;y++){off[y]=tot;for(int x=y;;x=(x-1)&y){if(__builtin_popcount(x)<=wmax)tot++;if(!x)break;}}off[N]=tot;
  uint16_t*sub=malloc(tot*2);{size_t k=0;for(int y=0;y<N;y++)for(int x=y;;x=(x-1)&y){if(__builtin_popcount(x)<=wmax)sub[k++]=x;if(!x)break;}}
  double g[4096];for(int m=0;m<=q;m++)g[m]=m?sat-(sat-1)*pow(0.5,m-1):0; /* saturating: hopeless words stop pulling */
  if(sat>0&&sat<=1.0001)for(int m=1;m<=q;m++)g[m]=1; if(sat<0)for(int m=1;m<=q;m++)g[m]=pow(m,-sat); /* sat<0: power law, for large q */
  FILE*fi=c>9?fopen(v[9],"r"):0;
  for(int x=0;x<N;x++)miss[x]=q;
  for(int y=0;y<N;y++){D[y]=rnd()%q;if(fi){int t;if(fscanf(fi,"%d",&t)==1&&t>=0&&t<q)D[y]=t;}for(int k=off[y];k<off[y+1];k++)if(cnt[(size_t)sub[k]*q+D[y]]++==0)miss[sub[k]]--;}
  int good=0,cand=0;for(int x=0;x<N;x++)if(__builtin_popcount(x)<=wmax){cand++;good+=!miss[x];}
  int best=good;memcpy(B,D,4*N);clock_t t0=clock();double T=T0;uint64_t it=0;double fr=0;
  while(1){
    if((it++&1023)==0){fr=(double)(clock()-t0)/CLOCKS_PER_SEC/sec;if(fr>=1)break;T=T0*pow(T1/T0,fr);}
    int y=rnd()%N,a=D[y],b=rnd()%(q-1);if(b>=a)b++;double d=0;
    for(int k=off[y];k<off[y+1];k++){int x=sub[k];uint16_t*p=cnt+(size_t)x*q;int m=miss[x],m2=m+(p[a]==1)-(p[b]==0);if(m2!=m)d+=g[m2]-g[m];}
    if(d<=0||u01()<exp(-d/T)){
      for(int k=off[y];k<off[y+1];k++){int x=sub[k];uint16_t*p=cnt+(size_t)x*q;int m=miss[x];if(--p[a]==0)m++;if(p[b]++==0)m--;if(!m!=!miss[x])good+=m?-1:1;miss[x]=m;}
      D[y]=b;if(good>best){best=good;memcpy(B,D,4*N);if(best>=stop)break;}
    }
  }
  printf("BEST %d of %d iters %llu\n",best,cand,(unsigned long long)it);
  for(int y=0;y<N;y++)printf("%d ",B[y]);puts("");return 0;}
