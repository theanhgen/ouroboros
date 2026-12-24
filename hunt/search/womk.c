/* Two-write WOM codes, known write number: second-write symbol of word y is f(L y),
   L a k x n binary matrix (columns c[i]), f any labelling of F_2^k with q symbols.
   A first-write word x is good if f takes all q values on the affine subspace
   Lx + span{c[i] : x_i = 0}. Words are counted per affine subspace by dynamic programming,
   so the cost barely depends on n. Linear codes are the case k=r, f=identity.
   Portable C99, one thread, k<=6. usage: womk n k q seed seconds tau0 tau1 sat */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include <time.h>
static uint64_t s[2];
static inline uint64_t rnd(void){uint64_t a=s[0],b=s[1];s[0]=b;a^=a<<23;s[1]=a^b^(a>>17)^(b>>26);return s[1]+b;}
static inline double u01(void){return (rnd()>>11)*(1.0/9007199254740992.0);}
#define MS 2825
static int n,k,q,K,S;static uint64_t mem[MS];static int dim[MS],add[MS][64];static uint8_t red[MS][64];
static double w[MS][64],w2[MS][64];static int nact,act[MS];
static uint16_t cnt[MS][64][64];static uint8_t miss[MS][64];static int col[64],f[64];static double g[65],sat;
static int find(uint64_t m,int d){for(int i=0;i<S;i++)if(mem[i]==m)return i;mem[S]=m;dim[S]=d;return S++;}
static void dp(double out[MS][64],const int*c){
  static double a[MS][64];memset(out,0,sizeof(double)*64*S);out[0][0]=1;
  for(int i=0;i<n;i++){memcpy(a,out,sizeof(double)*64*S);memset(out,0,sizeof(double)*64*S);
    for(int j=0;j<S;j++)for(int r=0;r<K;r++)if(a[j][r]!=0){out[j][red[j][r^c[i]]]+=a[j][r];int t=add[j][c[i]];out[t][red[t][r]]+=a[j][r];}}}
static double energy(double W[MS][64],double*bad){double e=0,b=0;for(int j=0;j<S;j++)for(int r=0;r<K;r++)if(W[j][r]!=0&&red[j][r]==r){int m=dim[j]<31&&(1<<dim[j])<q?99:miss[j][r];if(m){b+=W[j][r];e+=W[j][r]*(m==99?sat:g[m]);}}*bad=b;return e;}
int main(int c,char**v){if(c<9)return 1;n=atoi(v[1]);k=atoi(v[2]);q=atoi(v[3]);uint64_t seed=strtoull(v[4],0,10);double sec=atof(v[5]),t0=atof(v[6]),t1=atof(v[7]);sat=atof(v[8]);K=1<<k;
  s[0]=seed*0x9E3779B97F4A7C15ull+1;s[1]=seed^0xD1B54A32D192ED03ull;for(int i=0;i<20;i++)rnd();
  for(int m=1;m<=q;m++)g[m]=sat-(sat-1)*pow(.5,m-1);
  find(1,0);for(int j=0;j<S;j++){for(int x=0;x<K;x++){int r=x;for(int y=0;y<K;y++)if(mem[j]>>y&1&&(x^y)<r)r=x^y;red[j][x]=r;}
    for(int x=0;x<K;x++){if(mem[j]>>x&1){add[j][x]=j;continue;}uint64_t m=mem[j];for(int y=0;y<K;y++)if(mem[j]>>y&1)m|=1ull<<(y^x);add[j][x]=find(m,dim[j]+1);}}
  for(int j=0;j<S;j++)if((1<<dim[j])>=q)act[nact++]=j;
  for(int i=0;i<n;i++)col[i]=1+rnd()%(K-1);
  for(int z=0;z<K;z++)f[z]=u01()<.5&&q==K?z:rnd()%q;
  if(q==K||(seed&1))for(int z=0;z<K;z++)f[z]=z%q; /* odd seeds: start from the linear code */
  for(int a=0;a<nact;a++){int j=act[a];for(int r=0;r<K;r++)miss[j][r]=q;for(int z=0;z<K;z++)if(cnt[j][red[j][z]][f[z]]++==0)miss[j][red[j][z]]--;}
  dp(w,col);double bad,best=1e300,e=energy(w,&bad);int bc[64],bf[64];double all=pow(2,n);clock_t st=clock();double tau=t0;uint64_t it=0;
  int every=k<5?200:k==5?1000:2000;
  while(1){if((it++&255)==0){double fr=(double)(clock()-st)/CLOCKS_PER_SEC/sec;if(fr>=1)break;tau=t0*pow(t1/t0,fr);}
    double T=tau*e;
    if(it%every==0||q==K){int i=rnd()%n,o=col[i];col[i]=1+rnd()%(K-1);dp(w2,col);double b2,e2=energy(w2,&b2);
      if(e2<=e||u01()<exp((e-e2)/T)){memcpy(w,w2,sizeof(double)*64*S);e=e2;bad=b2;}else col[i]=o;
    }else{int z=rnd()%K,a=f[z],b=rnd()%(q-1);if(b>=a)b++;double d=0,db=0;
      for(int h=0;h<nact;h++){int j=act[h],r=red[j][z];uint16_t*p=cnt[j][r];int m=miss[j][r],m2=m+(p[a]==1)-(p[b]==0);if(m!=m2){d+=w[j][r]*(g[m2]-g[m]);db+=w[j][r]*((m2>0)-(m>0));}}
      if(d<=0||u01()<exp(-d/T)){for(int h=0;h<nact;h++){int j=act[h],r=red[j][z];uint16_t*p=cnt[j][r];if(--p[a]==0)miss[j][r]++;if(p[b]++==0)miss[j][r]--;}f[z]=b;e+=d;bad+=db;}}
    if(bad<best-.5){best=bad;memcpy(bc,col,sizeof bc);memcpy(bf,f,sizeof bf);}
    if((it&0xffff)==0)e=energy(w,&bad);
    if(e<1)break;
  }
  printf("BEST %.0f of %.0f iters %llu\n",all-best,all,(unsigned long long)it);
  for(int i=0;i<n;i++)printf("%d ",bc[i]);
  puts("");
  for(int z=0;z<K;z++)printf("%d ",bf[z]);
  puts("");return 0;}
