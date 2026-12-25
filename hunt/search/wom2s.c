/* Like wom2, but the second-write table is symmetric: rotating m groups of p bits (p prime)
   rotates the colours, which form c = (q-r)/p cycles of length p and r fixed colours.
   Then D(rot x) = rot D(x), a move recolours a whole orbit, and the space shrinks p-fold.
   Portable C99, one thread. usage: wom2s n q p m r seed seconds T0 T1 stop_at sat */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include <time.h>
static uint64_t s[2];
static inline uint64_t rnd(void){uint64_t a=s[0],b=s[1];s[0]=b;a^=a<<23;s[1]=a^b^(a>>17)^(b>>26);return s[1]+b;}
static inline double u01(void){return (rnd()>>11)*(1.0/9007199254740992.0);}
static int n,q,p,m,r,N,wmax,*miss,*D,*B,good;static uint16_t*cnt,*sub;static int*off;static double g[4097],en;
static int rot(int x){int y=x>>(m*p)<<(m*p);for(int j=0;j<m;j++){int b=(x>>(j*p))&((1<<p)-1);b=((b<<1)|(b>>(p-1)))&((1<<p)-1);y|=b<<(j*p);}return y;}
static inline int rc(int c){if(c>=q-r)return c;return c%p==p-1?c-p+1:c+1;}
static inline void put(int y,int b){int a=D[y];if(a==b)return;D[y]=b;
  for(int k=off[y];k<off[y+1];k++){int x=sub[k],mi=miss[x],m2=mi;uint16_t*t=cnt+(size_t)x*q;if(a>=0&&--t[a]==0)m2++;if(b>=0&&t[b]++==0)m2--;if(m2!=mi){en+=g[m2]-g[mi];good+=(m2==0)-(mi==0);miss[x]=m2;}}}
int main(int c,char**v){if(c<12)return 1;n=atoi(v[1]);q=atoi(v[2]);p=atoi(v[3]);m=atoi(v[4]);r=atoi(v[5]);uint64_t seed=strtoull(v[6],0,10);double sec=atof(v[7]),T0=atof(v[8]),T1=atof(v[9]);int stop=atoi(v[10]);double sat=atof(v[11]);
  if((q-r)%p||m*p>n)return 1;
  s[0]=seed*0x9E3779B97F4A7C15ull+1;s[1]=seed^0xD1B54A32D192ED03ull;for(int i=0;i<20;i++)rnd();
  N=1<<n;wmax=n;while(wmax>0&&(1<<(n-wmax))<q)wmax--;
  cnt=calloc((size_t)N*q,2);miss=malloc(4*N);D=malloc(4*N);B=malloc(4*N);off=malloc(4*(N+1));size_t tot=0;
  for(int y=0;y<N;y++){off[y]=tot;for(int x=y;;x=(x-1)&y){if(__builtin_popcount(x)<=wmax)tot++;if(!x)break;}}
  off[N]=tot;sub=malloc(tot*2);{size_t k=0;for(int y=0;y<N;y++)for(int x=y;;x=(x-1)&y){if(__builtin_popcount(x)<=wmax)sub[k++]=x;if(!x)break;}}
  for(int i=1;i<=q;i++)g[i]=sat<0?pow(i,-sat):sat-(sat-1)*pow(.5,i-1); /* sat<0: power law, for large q */
  for(int x=0;x<N;x++){miss[x]=q;D[x]=-1;if(__builtin_popcount(x)<=wmax)en+=g[q];}
  int*rep=malloc(4*N),*fix=malloc(4*N),nr=0,nf=0;
  for(int x=0;x<N;x++){int y=x,lo=1;for(int i=1;i<p;i++){y=rot(y);if(y<x)lo=0;}if(rot(x)==x)fix[nf++]=x;else if(lo)rep[nr++]=x;}
  for(int i=0;i<nr;i++){int y=rep[i],b=rnd()%q;for(int j=0;j<p;j++){put(y,b);y=rot(y);b=rc(b);}}
  if(r)for(int i=0;i<nf;i++)put(fix[i],q-r+rnd()%r);
  else for(int i=0;i<nf;i++)put(fix[i],rnd()%q);      /* no fixed colour: these words are simply free */
  int best=good;memcpy(B,D,4*N);clock_t st=clock();double T=T0,per=p*sat*4;uint64_t it=0;(void)per;
  while(1){if((it++&255)==0){double fr=(double)(clock()-st)/CLOCKS_PER_SEC/sec;if(fr>=1)break;T=T0*pow(T1/T0,fr);}
    double e0=en;int z=rnd()%(nr+nf);
    if(z<nr){int y=rep[z],a=D[y],b=rnd()%(q-1);if(b>=a)b++;int yy=y,bb=b;for(int j=0;j<p;j++){put(yy,bb);yy=rot(yy);bb=rc(bb);}
      double d=(en-e0)/p;if(d>0&&u01()>=exp(-d/T)){yy=y;bb=a;for(int j=0;j<p;j++){put(yy,bb);yy=rot(yy);bb=rc(bb);}}
    }else{int y=fix[z-nr],a=D[y],b=r?q-r+(int)(rnd()%r):(int)(rnd()%q);if(a==b)continue;put(y,b);double d=en-e0;if(d>0&&u01()>=exp(-d/T))put(y,a);}
    if(good>best){best=good;memcpy(B,D,4*N);if(best>=stop)break;}}
  printf("BEST %d of 0 iters %llu\n",best,(unsigned long long)it);
  for(int y=0;y<N;y++)printf("%d ",B[y]);
  puts("");return 0;}
