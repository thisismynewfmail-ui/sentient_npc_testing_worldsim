/*
 * Sentient World launcher.
 *
 * The executable carries its own payload: a ZIP archive (the embedded CPython runtime
 * and the game) appended after the program, followed by a 24-byte trailer:
 *     u64 payload offset | u64 payload size | "SWPAYLD1"
 * On first start the archive is unpacked (DEFLATE, CRC-checked) into
 *     %LOCALAPPDATA%\SentientWorldSim\<build id>
 * atomically (a temporary folder renamed when complete). Then the bundled Python runs
 * the game server, which opens the browser. Saves and settings live next to the .exe
 * in "SentientWorldData" (SENTIENT_EXE_DIR tells the game where that is).
 *
 * The same file compiles on Linux (for testing the unpacker): `cc -O2 launcher.c`.
 */
#define _CRT_SECURE_NO_WARNINGS
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shlobj.h>
#else
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#include <errno.h>
#endif

#define MAGIC "SWPAYLD1"

/* ------------------------------------------------------------------ CRC-32 */
static uint32_t crc_table[256];
static void crc_init(void) {
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++) c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
        crc_table[i] = c;
    }
}
static uint32_t crc32_buf(const unsigned char *p, size_t n) {
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < n; i++) c = crc_table[(c ^ p[i]) & 0xFF] ^ (c >> 8);
    return c ^ 0xFFFFFFFFu;
}

/* ------------------------------------------------------------------ inflate (RFC 1951) */
#define MAXBITS 15
#define MAXLCODES 286
#define MAXDCODES 30
#define MAXCODES (MAXLCODES + MAXDCODES)
#define FIXLCODES 288

typedef struct {
    unsigned char *out; size_t outlen, outcnt;
    const unsigned char *in; size_t inlen, incnt;
    int bitbuf, bitcnt;
    int err;
} inflate_state;

typedef struct { short *count; short *symbol; } huffman;

static int bits(inflate_state *s, int need) {
    long val = s->bitbuf;
    while (s->bitcnt < need) {
        if (s->incnt >= s->inlen) { s->err = 1; return 0; }
        val |= (long)(s->in[s->incnt++]) << s->bitcnt;
        s->bitcnt += 8;
    }
    s->bitbuf = (int)(val >> need);
    s->bitcnt -= need;
    return (int)(val & ((1L << need) - 1));
}

static int stored(inflate_state *s) {
    s->bitbuf = 0; s->bitcnt = 0;
    if (s->incnt + 4 > s->inlen) return 2;
    unsigned len = s->in[s->incnt] | (s->in[s->incnt + 1] << 8);
    unsigned nlen = s->in[s->incnt + 2] | (s->in[s->incnt + 3] << 8);
    s->incnt += 4;
    if (len != (~nlen & 0xffff)) return -2;
    if (s->incnt + len > s->inlen) return 2;
    if (s->outcnt + len > s->outlen) return 1;
    memcpy(s->out + s->outcnt, s->in + s->incnt, len);
    s->outcnt += len; s->incnt += len;
    return 0;
}

static int decode(inflate_state *s, const huffman *h) {
    int code = 0, first = 0, index = 0;
    for (int len = 1; len <= MAXBITS; len++) {
        code |= bits(s, 1);
        if (s->err) return -10;
        int count = h->count[len];
        if (code - count < first) return h->symbol[index + (code - first)];
        index += count; first += count; first <<= 1; code <<= 1;
    }
    return -10;
}

static int construct(huffman *h, const short *length, int n) {
    short offs[MAXBITS + 1];
    for (int len = 0; len <= MAXBITS; len++) h->count[len] = 0;
    for (int sym = 0; sym < n; sym++) h->count[length[sym]]++;
    if (h->count[0] == n) return 0;
    int left = 1;
    for (int len = 1; len <= MAXBITS; len++) { left <<= 1; left -= h->count[len]; if (left < 0) return left; }
    offs[1] = 0;
    for (int len = 1; len < MAXBITS; len++) offs[len + 1] = offs[len] + h->count[len];
    for (int sym = 0; sym < n; sym++) if (length[sym] != 0) h->symbol[offs[length[sym]]++] = (short)sym;
    return left;
}

static const short lbase[29] = {3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258};
static const short lext[29] = {0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5, 0};
static const short dbase[30] = {1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577};
static const short dext[30] = {0, 0, 0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11, 12, 12, 13, 13};

static int codes(inflate_state *s, const huffman *lencode, const huffman *distcode) {
    int symbol;
    do {
        symbol = decode(s, lencode);
        if (symbol < 0) return symbol;
        if (symbol < 256) {
            if (s->outcnt == s->outlen) return 1;
            s->out[s->outcnt++] = (unsigned char)symbol;
        } else if (symbol > 256) {
            symbol -= 257;
            if (symbol >= 29) return -10;
            int len = lbase[symbol] + bits(s, lext[symbol]);
            int dsym = decode(s, distcode);
            if (dsym < 0) return dsym;
            if (dsym >= 30) return -10;
            size_t dist = (size_t)(dbase[dsym] + bits(s, dext[dsym]));
            if (s->err) return 2;
            if (dist > s->outcnt) return -11;
            if (s->outcnt + (size_t)len > s->outlen) return 1;
            while (len--) { s->out[s->outcnt] = s->out[s->outcnt - dist]; s->outcnt++; }
        }
    } while (symbol != 256);
    return 0;
}

static int fixed(inflate_state *s) {
    static int virgin = 1;
    static short lencnt[MAXBITS + 1], lensym[FIXLCODES];
    static short distcnt[MAXBITS + 1], distsym[MAXDCODES];
    static huffman lencode, distcode;
    if (virgin) {
        short lengths[FIXLCODES];
        int sym;
        lencode.count = lencnt; lencode.symbol = lensym;
        distcode.count = distcnt; distcode.symbol = distsym;
        for (sym = 0; sym < 144; sym++) lengths[sym] = 8;
        for (; sym < 256; sym++) lengths[sym] = 9;
        for (; sym < 280; sym++) lengths[sym] = 7;
        for (; sym < FIXLCODES; sym++) lengths[sym] = 8;
        construct(&lencode, lengths, FIXLCODES);
        for (sym = 0; sym < MAXDCODES; sym++) lengths[sym] = 5;
        construct(&distcode, lengths, MAXDCODES);
        virgin = 0;
    }
    return codes(s, &lencode, &distcode);
}

static int dynamic(inflate_state *s) {
    short lengths[MAXCODES];
    short lencnt[MAXBITS + 1], lensym[MAXLCODES];
    short distcnt[MAXBITS + 1], distsym[MAXDCODES];
    huffman lencode = {lencnt, lensym}, distcode = {distcnt, distsym};
    static const short order[19] = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};
    int nlen = bits(s, 5) + 257, ndist = bits(s, 5) + 1, ncode = bits(s, 4) + 4;
    if (s->err) return 2;
    if (nlen > MAXLCODES || ndist > MAXDCODES) return -3;
    int index;
    for (index = 0; index < ncode; index++) lengths[order[index]] = (short)bits(s, 3);
    for (; index < 19; index++) lengths[order[index]] = 0;
    if (s->err) return 2;
    if (construct(&lencode, lengths, 19) != 0) return -4;
    index = 0;
    while (index < nlen + ndist) {
        int symbol = decode(s, &lencode);
        if (symbol < 0) return symbol;
        if (symbol < 16) lengths[index++] = (short)symbol;
        else {
            int len = 0;
            if (symbol == 16) { if (index == 0) return -5; len = lengths[index - 1]; symbol = 3 + bits(s, 2); }
            else if (symbol == 17) symbol = 3 + bits(s, 3);
            else symbol = 11 + bits(s, 7);
            if (s->err) return 2;
            if (index + symbol > nlen + ndist) return -6;
            while (symbol--) lengths[index++] = (short)len;
        }
    }
    if (lengths[256] == 0) return -9;
    int err = construct(&lencode, lengths, nlen);
    if (err && (err < 0 || nlen != lencode.count[0] + lencode.count[1])) return -7;
    err = construct(&distcode, lengths + nlen, ndist);
    if (err && (err < 0 || ndist != distcode.count[0] + distcode.count[1])) return -8;
    return codes(s, &lencode, &distcode);
}

/* returns 0 on success */
static int inflate_buf(unsigned char *dest, size_t destlen, const unsigned char *src, size_t srclen) {
    inflate_state s;
    memset(&s, 0, sizeof s);
    s.out = dest; s.outlen = destlen; s.in = src; s.inlen = srclen;
    int last, err;
    do {
        last = bits(&s, 1);
        int type = bits(&s, 2);
        if (s.err) return 2;
        err = type == 0 ? stored(&s) : type == 1 ? fixed(&s) : type == 2 ? dynamic(&s) : -1;
        if (err != 0) return err;
    } while (!last);
    return s.outcnt == destlen ? 0 : 3;
}

/* ------------------------------------------------------------------ platform helpers */
static void say(const char *fmt, const char *a) { printf(fmt, a); fflush(stdout); }

#ifdef _WIN32
static wchar_t *widen(const char *s) {
    int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, NULL, 0);
    wchar_t *w = (wchar_t *)malloc(sizeof(wchar_t) * (size_t)n);
    MultiByteToWideChar(CP_UTF8, 0, s, -1, w, n);
    return w;
}
static int make_dirs(const wchar_t *path) {
    wchar_t buf[4096];
    wcsncpy(buf, path, 4095); buf[4095] = 0;
    for (wchar_t *p = buf + 3; *p; p++) {
        if (*p == L'\\' || *p == L'/') { wchar_t c = *p; *p = 0; CreateDirectoryW(buf, NULL); *p = c; }
    }
    CreateDirectoryW(buf, NULL);
    return 0;
}
static int exists(const wchar_t *p) { return GetFileAttributesW(p) != INVALID_FILE_ATTRIBUTES; }
static void fail(const char *msg) {
    fprintf(stderr, "\n%s\n", msg);
    MessageBoxA(NULL, msg, "Sentient World", MB_ICONERROR | MB_OK);
    exit(1);
}
#else
static int make_dirs(const char *path) {
    char buf[4096];
    strncpy(buf, path, 4095); buf[4095] = 0;
    for (char *p = buf + 1; *p; p++) if (*p == '/') { *p = 0; mkdir(buf, 0755); *p = '/'; }
    mkdir(buf, 0755);
    return 0;
}
static int exists(const char *p) { struct stat st; return stat(p, &st) == 0; }
static void fail(const char *msg) { fprintf(stderr, "\n%s\n", msg); exit(1); }
#endif

static uint16_t rd16(const unsigned char *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static uint32_t rd32(const unsigned char *p) { return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); }
static uint64_t rd64(const unsigned char *p) { return (uint64_t)rd32(p) | ((uint64_t)rd32(p + 4) << 32); }

/* ------------------------------------------------------------------ unpack the payload */
/* dest: folder (UTF-8 on POSIX, wide on Windows handled inside) */
static int unpack(const unsigned char *zip, size_t zlen, const char *dest_utf8) {
    /* find the end of central directory */
    if (zlen < 22) return -1;
    size_t eocd = (size_t)-1;
    for (size_t i = zlen - 22 + 1; i-- > 0 && zlen - i < 70000;) {
        if (rd32(zip + i) == 0x06054b50) { eocd = i; break; }
    }
    if (eocd == (size_t)-1) return -2;
    unsigned entries = rd16(zip + eocd + 10);
    size_t cd = rd32(zip + eocd + 16);
    size_t p = cd;
    unsigned done = 0;
    int last_pct = -1;
    for (unsigned e = 0; e < entries; e++) {
        if (p + 46 > zlen || rd32(zip + p) != 0x02014b50) return -3;
        unsigned method = rd16(zip + p + 10);
        uint32_t crc = rd32(zip + p + 16);
        size_t csize = rd32(zip + p + 20), usize = rd32(zip + p + 24);
        unsigned nlen = rd16(zip + p + 28), xlen = rd16(zip + p + 30), clen = rd16(zip + p + 32);
        size_t lho = rd32(zip + p + 42);
        char name[2048];
        if (nlen >= sizeof name) return -4;
        memcpy(name, zip + p + 46, nlen); name[nlen] = 0;
        p += 46 + nlen + xlen + clen;
        if (lho + 30 > zlen || rd32(zip + lho) != 0x04034b50) return -5;
        size_t data = lho + 30 + rd16(zip + lho + 26) + rd16(zip + lho + 28);
        if (data + csize > zlen) return -6;
        char full[4096];
        snprintf(full, sizeof full, "%s/%s", dest_utf8, name);
#ifdef _WIN32
        for (char *q = full; *q; q++) if (*q == '/') *q = '\\';
#endif
        size_t fl = strlen(full);
        int is_dir = fl > 0 && (full[fl - 1] == '/' || full[fl - 1] == '\\');
        /* make the parent folders */
        char parent[4096];
        strcpy(parent, full);
        char *slash = NULL;
        for (char *q = parent; *q; q++) if (*q == '/' || *q == '\\') slash = q;
        if (is_dir) {
#ifdef _WIN32
            wchar_t *w = widen(full); make_dirs(w); free(w);
#else
            make_dirs(full);
#endif
            done++;
            continue;
        }
        if (slash) {
            *slash = 0;
#ifdef _WIN32
            wchar_t *w = widen(parent); make_dirs(w); free(w);
#else
            make_dirs(parent);
#endif
        }
        unsigned char *buf = (unsigned char *)malloc(usize ? usize : 1);
        if (!buf) return -7;
        if (method == 0) {
            if (csize != usize) { free(buf); return -8; }
            memcpy(buf, zip + data, usize);
        } else if (method == 8) {
            int r = inflate_buf(buf, usize, zip + data, csize);
            if (r != 0) { free(buf); fprintf(stderr, "inflate error %d in %s\n", r, name); return -9; }
        } else { free(buf); return -10; }
        if (crc32_buf(buf, usize) != crc) { free(buf); fprintf(stderr, "CRC mismatch in %s\n", name); return -11; }
#ifdef _WIN32
        wchar_t *wf = widen(full);
        FILE *f = _wfopen(wf, L"wb");
        free(wf);
#else
        FILE *f = fopen(full, "wb");
#endif
        if (!f) { free(buf); fprintf(stderr, "cannot write %s\n", full); return -12; }
        if (usize && fwrite(buf, 1, usize, f) != usize) { fclose(f); free(buf); return -13; }
        fclose(f);
        free(buf);
        done++;
        int pct = (int)(done * 100 / (entries ? entries : 1));
        if (pct / 10 != last_pct / 10) { printf("\r  unpacking... %3d%%", pct); fflush(stdout); last_pct = pct; }
    }
    printf("\r  unpacking... done      \n");
    return 0;
}

/* ------------------------------------------------------------------ main */
#ifdef _WIN32
static unsigned char *read_self(size_t *len_out, wchar_t *exe_dir, size_t exe_dir_cap) {
    wchar_t path[4096];
    GetModuleFileNameW(NULL, path, 4096);
    wcsncpy(exe_dir, path, exe_dir_cap - 1);
    wchar_t *bs = wcsrchr(exe_dir, L'\\');
    if (bs) *bs = 0;
    FILE *f = _wfopen(path, L"rb");
    if (!f) return NULL;
#else
static unsigned char *read_self_path(const char *path, size_t *len_out) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
#endif
    fseek(f, 0, SEEK_END);
    long long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    unsigned char *buf = (unsigned char *)malloc((size_t)n);
    if (!buf) { fclose(f); return NULL; }
    if (fread(buf, 1, (size_t)n, f) != (size_t)n) { fclose(f); free(buf); return NULL; }
    fclose(f);
    *len_out = (size_t)n;
    return buf;
}

static int locate_payload(const unsigned char *self, size_t len, size_t *off, size_t *size) {
    if (len < 24) return -1;
    const unsigned char *t = self + len - 24;
    if (memcmp(t + 16, MAGIC, 8) != 0) return -1;
    *off = (size_t)rd64(t);
    *size = (size_t)rd64(t + 8);
    if (*off + *size > len - 24) return -2;
    return 0;
}

/* the build id is stored as a tiny file named BUILD_ID at the start of the archive's directory */
static void build_id(const unsigned char *zip, size_t zlen, char *out, size_t cap) {
    snprintf(out, cap, "%08x", crc32_buf(zip, zlen > 65536 ? 65536 : zlen) ^ (uint32_t)zlen);
}

#ifdef _WIN32
int wmain(int argc, wchar_t **argv) {
    crc_init();
    SetConsoleOutputCP(CP_UTF8);
    SetConsoleTitleW(L"Sentient World - server (close this window to quit)");
    printf("Sentient World: Rust & Bloom\n");
    wchar_t exe_dir[4096];
    size_t len = 0;
    unsigned char *self = read_self(&len, exe_dir, 4096);
    if (!self) fail("Could not read the program file.");
    size_t off, size;
    if (locate_payload(self, len, &off, &size) != 0) fail("This executable has no game payload attached (corrupt download?).");
    char id[64];
    build_id(self + off, size, id, sizeof id);
    wchar_t base[4096];
    DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", base, 4096);
    if (n == 0 || n >= 4096) wcscpy(base, exe_dir);
    wchar_t root[4096], target[4096], marker[4096];
    _snwprintf(root, 4096, L"%ls\\SentientWorldSim", base);
    _snwprintf(target, 4096, L"%ls\\%hs", root, id);
    _snwprintf(marker, 4096, L"%ls\\.complete", target);
    if (!exists(marker)) {
        printf("First start: preparing the game (this happens once)...\n");
        wchar_t tmp[4096];
        _snwprintf(tmp, 4096, L"%ls\\%hs.partial%lu", root, id, (unsigned long)GetCurrentProcessId());
        make_dirs(tmp);
        char tmp8[8192];
        WideCharToMultiByte(CP_UTF8, 0, tmp, -1, tmp8, sizeof tmp8, NULL, NULL);
        int r = unpack(self + off, size, tmp8);
        if (r != 0) { char m[256]; snprintf(m, sizeof m, "Unpacking the game failed (code %d). Is the disk full?", r); fail(m); }
        wchar_t tmark[4096];
        _snwprintf(tmark, 4096, L"%ls\\.complete", tmp);
        FILE *mf = _wfopen(tmark, L"wb"); if (mf) { fputs("ok", mf); fclose(mf); }
        if (!MoveFileExW(tmp, target, 0)) {
            if (!exists(marker)) fail("Could not finish installing the game files.");
        }
    }
    free(self);
    /* command line: python.exe -X utf8 main.py [args...] */
    wchar_t py[4096], mainpy[4096];
    _snwprintf(py, 4096, L"%ls\\runtime\\python.exe", target);
    _snwprintf(mainpy, 4096, L"%ls\\app\\main.py", target);
    if (!exists(py)) fail("The bundled Python runtime is missing. Delete %LOCALAPPDATA%\\SentientWorldSim and start again.");
    wchar_t cmd[32768];
    _snwprintf(cmd, 32768, L"\"%ls\" -X utf8 \"%ls\"", py, mainpy);
    for (int i = 1; i < argc; i++) { wcscat(cmd, L" \""); wcscat(cmd, argv[i]); wcscat(cmd, L"\""); }
    SetEnvironmentVariableW(L"SENTIENT_EXE_DIR", exe_dir);
    SetEnvironmentVariableW(L"PYTHONIOENCODING", L"utf-8");
    STARTUPINFOW si; PROCESS_INFORMATION pi;
    memset(&si, 0, sizeof si); si.cb = sizeof si;
    memset(&pi, 0, sizeof pi);
    /* let the Python process handle Ctrl+C / close (it saves the world first) */
    SetConsoleCtrlHandler(NULL, TRUE);
    if (!CreateProcessW(py, cmd, NULL, NULL, FALSE, 0, NULL, target, &si, &pi)) fail("Could not start the game server.");
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 0;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess); CloseHandle(pi.hThread);
    if (code != 0) { printf("\nThe server stopped with code %lu. Press Enter to close.\n", (unsigned long)code); getchar(); }
    return (int)code;
}
#else
/* POSIX test harness: ./launcher <file-with-payload> <dest-dir> */
int main(int argc, char **argv) {
    crc_init();
    if (argc < 3) { fprintf(stderr, "usage: %s <exe> <dest>\n", argv[0]); return 2; }
    size_t len = 0;
    unsigned char *self = read_self_path(argv[1], &len);
    if (!self) fail("cannot read input");
    size_t off, size;
    int r = locate_payload(self, len, &off, &size);
    if (r) { fprintf(stderr, "no payload (%d)\n", r); return 1; }
    char id[64];
    build_id(self + off, size, id, sizeof id);
    printf("payload at %zu, %zu bytes, build %s\n", off, size, id);
    make_dirs(argv[2]);
    r = unpack(self + off, size, argv[2]);
    printf("unpack -> %d\n", r);
    free(self);
    return r ? 1 : 0;
}
#endif
