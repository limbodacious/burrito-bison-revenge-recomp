
/* BBR-TESSCACHE: remembers finished triangulations, so an unchanged letter or
 * shape is worked out once instead of every frame. The key is every input byte
 * and option, compared in full, so a hit returns exactly what a new run would.
 * Contours are recorded first and only turned into a mesh on a miss. Two
 * generations: when the young one passes TC_CAP the old one is dropped. */
#include <string.h>
#include <stdint.h>
#define TC_SLOTS 8192u
#ifndef TC_CAP
#define TC_CAP (24u << 20)
#endif
typedef struct TcEntry {
	struct TcEntry* next;
	uint64_t hash;
	uint32_t keyLen, vBytes, iBytes, eBytes;
	int vertexCount, elementCount;
	unsigned char data[];           /* key, vertices, vertexIndices, elements */
} TcEntry;
static TcEntry* tcGen[2][TC_SLOTS];
static size_t tcBytes[2];
unsigned tessCacheHits, tessCacheMisses;

static void* tcRoom( TESStesselator* t, size_t add )
{
	if ( t->recLen + add > t->recCap ) {
		size_t cap = t->recCap ? t->recCap : 1024;
		unsigned char* p;
		while ( cap < t->recLen + add ) cap *= 2;
		p = (unsigned char*)realloc( t->rec, cap );
		if ( p == NULL ) { t->status = TESS_STATUS_OUT_OF_MEMORY; return NULL; }
		t->rec = p; t->recCap = cap;
	}
	t->recLen += add;
	return t->rec + t->recLen - add;
}

void tessAddContour( TESStesselator *tess, int size, const void* vertices, int stride, int numVertices )
{
	const unsigned char* src = (const unsigned char*)vertices;
	int32_t* h;
	TESSreal* d;
	int i;
	if ( size < 2 ) size = 2;
	if ( size > 3 ) size = 3;
	if ( numVertices < 0 ) numVertices = 0;
	h = (int32_t*)tcRoom( tess, 12 + (size_t)numVertices * size * sizeof(TESSreal) );
	if ( h == NULL ) return;
	h[0] = size; h[1] = numVertices; h[2] = tess->reverseContours;
	d = (TESSreal*)( h + 3 );
	for ( i = 0; i < numVertices; ++i, src += stride, d += size )
		memcpy( d, src, size * sizeof(TESSreal) );
}

static uint64_t tcHash( const unsigned char* p, size_t n )
{
	uint64_t h = 0x9E3779B97F4A7C15ull ^ n;
	for ( ; n >= 4; p += 4, n -= 4 ) {
		uint32_t w; memcpy( &w, p, 4 );
		h = ( h ^ w ) * 0xFF51AFD7ED558CCDull; h ^= h >> 32;
	}
	return h;
}

static void tcInsert( TcEntry* e, size_t bytes )
{
	uint32_t s = (uint32_t)e->hash % TC_SLOTS;
	if ( tcBytes[0] + bytes > TC_CAP ) {
		uint32_t i;
		for ( i = 0; i < TC_SLOTS; ++i ) {
			TcEntry* o = tcGen[1][i];
			while ( o ) { TcEntry* nx = o->next; free( o ); o = nx; }
			tcGen[1][i] = tcGen[0][i]; tcGen[0][i] = NULL;
		}
		tcBytes[1] = tcBytes[0]; tcBytes[0] = 0;
	}
	e->next = tcGen[0][s]; tcGen[0][s] = e; tcBytes[0] += bytes;
}

static size_t tcSize( const TcEntry* e )
{
	return sizeof(TcEntry) + e->keyLen + e->vBytes + e->iBytes + e->eBytes;
}

static void* tcCopy( const void* src, size_t n )
{
	void* p = malloc( n ? n : 1 );
	if ( p ) memcpy( p, src, n );
	return p;
}

int tessTesselate( TESStesselator *tess, int windingRule, int elementType,
				  int polySize, int vertexSize, const TESSreal* normal )
{
	int32_t* k;
	size_t len, at, contours = tess->recLen;
	uint64_t hash;
	int g, rc;
	const int cacheable = tess->status == TESS_STATUS_OK && normal == NULL && contours > 0
		&& tess->alloc.memalloc == heapAlloc && tess->normal[0] == 0 && tess->normal[1] == 0 && tess->normal[2] == 0;
	if ( vertexSize < 2 ) vertexSize = 2;
	if ( vertexSize > 3 ) vertexSize = 3;
	k = (int32_t*)tcRoom( tess, 20 );
	if ( k == NULL ) return 0;
	k[0] = windingRule; k[1] = elementType; k[2] = polySize; k[3] = vertexSize; k[4] = tess->processCDT;
	len = tess->recLen; tess->recLen = 0;
	hash = tcHash( tess->rec, len );
	for ( g = 0; cacheable && g < 2; ++g ) {
		TcEntry** pp = &tcGen[g][(uint32_t)hash % TC_SLOTS];
		for ( ; *pp; pp = &(*pp)->next ) {
			TcEntry* e = *pp;
			const unsigned char* d = e->data + e->keyLen;
			if ( e->hash != hash || e->keyLen != len || memcmp( e->data, tess->rec, len ) != 0 ) continue;
			free( tess->vertices ); free( tess->vertexIndices ); free( tess->elements );
			tess->vertices = (TESSreal*)tcCopy( d, e->vBytes );
			tess->vertexIndices = (TESSindex*)tcCopy( d + e->vBytes, e->iBytes );
			tess->elements = (TESSindex*)tcCopy( d + e->vBytes + e->iBytes, e->eBytes );
			tess->vertexCount = e->vertexCount; tess->elementCount = e->elementCount;
			if ( !tess->vertices || !tess->vertexIndices || !tess->elements ) {
				tess->status = TESS_STATUS_OUT_OF_MEMORY;
				return 0;
			}
			if ( g == 1 ) {         /* still in use: keep it with the young ones */
				*pp = e->next; tcBytes[1] -= tcSize( e ); tcInsert( e, tcSize( e ) );
			}
			++tessCacheHits;
			return 1;
		}
	}
	++tessCacheMisses;
	{
		const int rev = tess->reverseContours;
		for ( at = 0; at < contours; ) {
			const int32_t* h = (const int32_t*)( tess->rec + at );
			tess->reverseContours = h[2];
			tessAddContourNow( tess, h[0], h + 3, h[0] * (int)sizeof(TESSreal), h[1] );
			at += 12 + (size_t)h[1] * h[0] * sizeof(TESSreal);
		}
		tess->reverseContours = rev;
	}
	rc = tessTesselateNow( tess, windingRule, elementType, polySize, vertexSize, normal );
	if ( rc && cacheable ) {
		const uint32_t vb = (uint32_t)( sizeof(TESSreal) * tess->vertexCount * vertexSize );
		const uint32_t ib = (uint32_t)( sizeof(TESSindex) * tess->vertexCount );
		const uint32_t eb = (uint32_t)( sizeof(TESSindex) * tess->elementCount
			* ( elementType == TESS_BOUNDARY_CONTOURS ? 2 : elementType == TESS_CONNECTED_POLYGONS ? polySize * 2 : polySize ) );
		const size_t total = sizeof(TcEntry) + len + vb + ib + eb;
		TcEntry* e = total < TC_CAP / 8 ? (TcEntry*)malloc( total ) : NULL;
		if ( e ) {
			unsigned char* d = e->data;
			e->hash = hash; e->keyLen = (uint32_t)len; e->vBytes = vb; e->iBytes = ib; e->eBytes = eb;
			e->vertexCount = tess->vertexCount; e->elementCount = tess->elementCount;
			memcpy( d, tess->rec, len ); d += len;
			memcpy( d, tess->vertices, vb ); d += vb;
			memcpy( d, tess->vertexIndices, ib ); d += ib;
			memcpy( d, tess->elements, eb );
			tcInsert( e, total );
		}
	}
	return rc;
}
