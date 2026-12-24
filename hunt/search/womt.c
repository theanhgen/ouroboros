/* t-write WOM codes, known write number, n<=10. A code is a chain of colourings D_t,...,D_2:
   G_t = all words; G_{i-1} = words from which every colour of D_i is reachable inside G_i;
   M_1 = |G_1|. Each colouring is annealed inside the good set of the next one; the outer loop
   re-anneals the chain from a random level down, with colour counts varied, and keeps the chain
   if the product M_1*...*M_t does not drop (small drops allowed early).
   Portable C99, one thread. usage: womt n t seed seconds  -> prints every improvement */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include <time.h>
static uint64_t s[2];
static inline uint64_t rnd(void){uint64_t a=s[0],b=s[1];s[0]=b;a^=a<<23;s[1]=a^b^(a>>17)^(b>>26);return s[1]+b;}
static inline double u01(void){return (rnd()>>11)*(1.0/9007199254740992.0);}
#define NN 1024
static int n,N;static uint16_t cnt[NN*256];
/* anneal D (q colours) on allowed words A; good words to out; returns their number (best seen) */
static int anneal(const uint8_t*A,int q,int*D,uint8_t*out,int warm,long steps,double T0,double T1,double sat,const double*lam){
  static int miss[NN],cap[NN],pts[NN],B[NN];static double g[260];int np=0,good=0,best=-1;
  for(int m=0;m<=q;m++)g[m]=m?sat-(sat-1)*pow(.5,m-1):0;
  memset(cnt,0,sizeof(uint16_t)*N*q);memset(cap,0,sizeof cap);
  for(int y=0;y<N;y++){if(!A[y]){D[y]=-1;continue;}pts[np++]=y;for(int x=y;;x=(x-1)&y){cap[x]++;if(!x)break;}}
  if(np<q)return 0;
  for(int x=0;x<N;x++)miss[x]=q;
  for(int i=0;i<np;i++){int y=pts[i];if(!warm||D[y]<0||D[y]>=q)D[y]=rnd()%q;for(int x=y;;x=(x-1)&y){if(cnt[x*q+D[y]]++==0)miss[x]--;if(!x)break;}}
  for(int x=0;x<N;x++)good+=!miss[x];
  double T=T0;
  for(long it=0;it<steps;it++){
    if((it&255)==0)T=T0*pow(T1/T0,(double)it/steps);
    int y=pts[rnd()%np],a=D[y],b=rnd()%(q-1);if(b>=a)b++;double d=0;
    for(int x=y;;x=(x-1)&y){if(cap[x]>=q){uint16_t*p=cnt+x*q;int m=miss[x],m2=m+(p[a]==1)-(p[b]==0);if(m!=m2)d+=lam[__builtin_popcount(x)]*(g[m2]-g[m]);}if(!x)break;}
    if(d<=0||u01()<exp(-d/T)){for(int x=y;;x=(x-1)&y){uint16_t*p=cnt+x*q;int m=miss[x];if(--p[a]==0)m++;if(p[b]++==0)m--;if(!m!=!miss[x])good+=m?-1:1;miss[x]=m;if(!x)break;}D[y]=b;}
    if(good>best){best=good;memcpy(B,D,4*N);for(int x=0;x<N;x++)out[x]=!miss[x];}
  }
  memcpy(D,B,4*N);return best;}
int main(int c,char**v){if(c<5)return 1;n=atoi(v[1]);int t=atoi(v[2]);uint64_t seed=strtoull(v[3],0,10);double sec=atof(v[4]);N=1<<n;
  s[0]=seed*0x9E3779B97F4A7C15ull+1;s[1]=seed^0xD1B54A32D192ED03ull;for(int i=0;i<20;i++)rnd();
  static int D[16][NN],E[16][NN];static uint8_t G[17][NN],H[17][NN];int M[17],Q[17];double cur=0,top=0;clock_t st=clock();
  memset(G[t],1,N);M[t]=0;long fails=0;
  while(1){double fr=(double)(clock()-st)/CLOCKS_PER_SEC/sec;if(fr>=1)break;
    memcpy(E,D,sizeof D);memcpy(H,G,sizeof G);memcpy(Q,M,sizeof M);
    int lev=t,fresh=cur==0||fails>400;if(fresh){cur=0;fails=0;}
    if(fresh){for(int i=2;i<=t;i++)Q[i]=2+rnd()%(i==t?(1<<(n/2+1)):(1<<(n/2+1)));}
    else{lev=2+rnd()%(t-1);if(rnd()%2){int d=rnd()%2?1:-1;Q[lev]+=d;}if(rnd()%4==0&&lev>2){int j=2+rnd()%(lev-1);Q[j]+=rnd()%2?1:-1;}}
    double prod=1,sat=1.5+u01()*2.5,T0=.3+u01()*.7;int ok=1;long steps=(long)(3000*(1+rnd()%16))*(n<7?1:n-5);int warm=!fresh&&rnd()%3;
    if(warm)T0*=.35;
    for(int i=lev;i>=2&&ok;i--){if(Q[i]<2||Q[i]>250){ok=0;break;}double lam[17];double tilt=(u01()-.5)*.4;for(int w=0;w<=n;w++)lam[w]=exp(tilt*(w-n/2.));
      int m=anneal(H[i],Q[i],E[i],H[i-1],warm,steps,T0,T0*.2,sat,lam);if(m<2)ok=0;if(i==2)Q[1]=m;}
    if(!ok){fails++;continue;}
    for(int i=1;i<=t;i++)prod*=Q[i];
    if(prod>=cur*(1-.03*u01()*(rnd()%4==0))){if(prod>cur)fails=0;else fails++;cur=prod;memcpy(D,E,sizeof D);memcpy(G,H,sizeof G);memcpy(M,Q,sizeof M);
      if(prod>top){top=prod;printf("BEST %.0f sizes",prod);for(int i=1;i<=t;i++)printf(" %d",M[i]);printf(" | ");for(int x=0;x<N;x++)if(G[1][x])printf("%d ",x);
        for(int i=2;i<=t;i++){printf("| ");for(int x=0;x<N;x++)printf("%d ",D[i][x]);}puts("");fflush(stdout);}
    }else fails++;
  }
  return 0;}
