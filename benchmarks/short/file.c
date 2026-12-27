#include <stdbool.h>
#include <stdint.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <stdlib.h>
#include <errno.h>
#ifdef ZAZA
extern bool zaza(const uint8_t*,size_t,const uint8_t*,size_t,uint8_t**,size_t*);
#define vcdiff_decode zaza
#else
#include <encodings/encoding_vcdiff.h>
#endif
static const uint8_t *load(const char *name,size_t *size) {
 int fd=open(name,O_RDONLY);
 struct stat st;
 if (fd<0 || fstat(fd,&st))exit(2);
 *size=st.st_size;
 const uint8_t *p=*size?mmap(0,*size,PROT_READ,MAP_PRIVATE,fd,0):(const uint8_t*)"";
 if(p==MAP_FAILED)exit(2);
 close(fd);return p;
}
int main(int argc,char **argv){
 if(argc!=4)return 2;
 size_t sn,pn,n=0;
 const uint8_t *s=load(argv[1],&sn), *p=load(argv[2],&pn);
 uint8_t *out=NULL;
 if(!vcdiff_decode(p,pn,s,sn,&out,&n))return 1;
 int fd=open(argv[3],O_CREAT|O_TRUNC|O_WRONLY,0600);
 if(fd<0)return 2;
 for(size_t k=0;k<n;){
  ssize_t w=write(fd,out+k,n-k);
  if(w<0 && errno==EINTR)continue;
  if(w<=0)return 3;
  k+=w;
 }
 return close(fd)!=0;
}
