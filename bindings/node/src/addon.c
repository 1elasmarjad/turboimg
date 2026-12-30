/* Connects Node to the turboimg engine. It moves bytes: inputs are JavaScript buffers or files,
   the options are one blob, and the answer is a buffer or a file. It knows nothing about images. */
#define _GNU_SOURCE
#include <stdatomic.h>
#include <stdint.h>
#ifdef _WIN32
#include "win.h"
#else
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#endif

#include <node_api.h>

typedef int32_t (*run_fn)(uint32_t kind, uint32_t crowd, uint32_t threads, const uint8_t *opts, size_t opts_len, const uint8_t *main, size_t main_len,
                          const uint8_t *aux, size_t aux_len, const uint64_t *table, size_t table_len, const uint8_t *inks, size_t inks_len, uint64_t memory,
                          uint64_t *out, size_t out_len);
typedef int32_t (*take_fn)(uint64_t, uint64_t handle, uint8_t *data, size_t data_len, uint8_t *json, size_t json_len, uint8_t *blobs, size_t blobs_len);

typedef uint64_t (*memory_new_fn)(void);
typedef uint64_t (*memory_trim_fn)(uint64_t memory, uint64_t most);
typedef int32_t (*memory_drop_fn)(uint64_t memory);
typedef const char *(*why_fn)(void);

static run_fn engine_run;
static take_fn engine_take;
static memory_new_fn engine_memory_new;
static memory_trim_fn engine_memory_trim;
static memory_drop_fn engine_memory_drop;
static why_fn engine_why;
static char load_error[512];

/* The profile for CMYK pictures without one. A file, mapped once; pages nobody needs are never read. */
static const uint8_t *inks;
static size_t inks_len;

/* Buffers of finished jobs, kept for the next ones, since fresh memory is slow to touch for the first time.
   They hold no more than `keep_most` bytes together, which sharp.cache() sets. */
#define SHELF 16
static atomic_ullong shelf[SHELF];
static atomic_ullong kept, kept_high;
static atomic_ullong keep_most = 50 * 1024 * 1024;

static uint64_t borrow_memory(void) {
  for (int i = 0; i < SHELF; i++) {
    uint64_t m = atomic_exchange(&shelf[i], 0);
    if (!m) continue;
    atomic_fetch_sub(&kept, engine_memory_trim(m, UINT64_MAX));
    return m;
  }
  return engine_memory_new();
}

static void return_memory(uint64_t m) {
  if (!m) return;
  uint64_t most = atomic_load(&keep_most), others = atomic_load(&kept);
  uint64_t size = engine_memory_trim(m, others < most ? most - others : 0);
  /* Counted before it is on the shelf, since the next job may take it at once. */
  uint64_t now = atomic_fetch_add(&kept, size) + size;
  if (now > atomic_load(&kept_high)) atomic_store(&kept_high, now);
  if (size) {
    for (int i = 0; i < SHELF; i++) {
      unsigned long long empty = 0;
      if (atomic_compare_exchange_strong(&shelf[i], &empty, m)) return;
    }
  }
  atomic_fetch_sub(&kept, size);
  engine_memory_drop(m);
}

/* Threads one job may use, or 0 for all of them. */
static atomic_uint threads_most;

/* Jobs waiting for a worker thread, and jobs on one. */
static atomic_int waiting, working;
/* How many threads libuv gives us: jobs beyond that wait. */
static int slots = 4;

/* Jobs running now, counting the ones about to. */
static uint32_t crowd(void) {
  int n = atomic_load(&waiting) + atomic_load(&working);
  return n < 1 ? 1 : n > slots ? (uint32_t)slots : (uint32_t)n;
}

enum { STATE_OK, STATE_MISSING, STATE_UNREADABLE };

/* One input: bytes that JavaScript owns, or a file to read on the worker thread. */
typedef struct {
  const uint8_t *data;
  size_t len;
  char *path;
  int state;
  int mapped;
  uint8_t *owned;
} input_t;

typedef struct {
  uint32_t kind;
  uint8_t *opts;
  size_t opts_len;
  input_t *inputs;
  uint32_t n_inputs;
  char *out_path;
  /* The answer. */
  uint8_t *data, *json, *blobs;
  size_t data_len, json_len, blobs_len;
  /* The data is a list of files, to go next to out_path. */
  int tree;
  char error[512];
  napi_ref keep, callback;
  napi_async_work work;
} job_t;

static uint8_t nothing[1];

static int load_engine(void) {
#ifdef _WIN32
  char path[MAX_PATH];
  HMODULE self, lib;
  GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, (LPCSTR)&load_engine, &self);
  GetModuleFileNameA(self, path, sizeof path);
  char *slash = strrchr(path, '\\');
  snprintf(slash ? slash + 1 : path, sizeof path - (slash ? slash + 1 - path : 0), "turboimg.dll");
  lib = LoadLibraryA(path);
  if (!lib) {
    snprintf(load_error, sizeof load_error, "could not load %s (error %lu)", path, GetLastError());
    return 0;
  }
  engine_run = (run_fn)(void *)GetProcAddress(lib, "ti_sharp_run");
  engine_take = (take_fn)(void *)GetProcAddress(lib, "ti_sharp_take");
  engine_memory_new = (memory_new_fn)(void *)GetProcAddress(lib, "ti_sharp_memory_new");
  engine_memory_trim = (memory_trim_fn)(void *)GetProcAddress(lib, "ti_sharp_memory_trim");
  engine_memory_drop = (memory_drop_fn)(void *)GetProcAddress(lib, "ti_sharp_memory_drop");
  engine_why = (why_fn)(void *)GetProcAddress(lib, "blood_last_trap_msg");
#else
  char path[4096];
  Dl_info info;
  if (!dladdr((void *)&load_engine, &info)) return 0;
  const char *slash = strrchr(info.dli_fname, '/');
  int dir = slash ? (int)(slash - info.dli_fname + 1) : 0;
#ifdef __APPLE__
  const char *name = "libturboimg.dylib";
#else
  const char *name = "libturboimg.so";
#endif
  snprintf(path, sizeof path, "%.*s%s", dir, info.dli_fname, name);
  void *lib = dlopen(path, RTLD_NOW | RTLD_LOCAL);
  if (!lib) {
    snprintf(load_error, sizeof load_error, "%s", dlerror());
    return 0;
  }
  engine_run = (run_fn)dlsym(lib, "ti_sharp_run");
  engine_take = (take_fn)dlsym(lib, "ti_sharp_take");
  engine_memory_new = (memory_new_fn)dlsym(lib, "ti_sharp_memory_new");
  engine_memory_trim = (memory_trim_fn)dlsym(lib, "ti_sharp_memory_trim");
  engine_memory_drop = (memory_drop_fn)dlsym(lib, "ti_sharp_memory_drop");
  engine_why = (why_fn)dlsym(lib, "blood_last_trap_msg");
#endif
  if (!engine_run || !engine_take || !engine_memory_new || !engine_memory_trim || !engine_memory_drop) {
    snprintf(load_error, sizeof load_error, "the turboimg library is out of date");
    return 0;
  }
  return 1;
}

static char *text_of(napi_env env, napi_value v) {
  size_t n = 0;
  if (napi_get_value_string_utf8(env, v, NULL, 0, &n) != napi_ok) return NULL;
  char *s = malloc(n + 1);
  if (s) napi_get_value_string_utf8(env, v, s, n + 1, &n);
  return s;
}

static void read_input(input_t *in) {
  if (!in->path) return;
#ifdef _WIN32
  wchar_t wide[4096];
  FILE *f = NULL;
  int fits = MultiByteToWideChar(CP_UTF8, 0, in->path, -1, wide, 4096);
  if (fits) f = _wfopen(wide, L"rb");
  if (!f) {
    in->state = !fits || errno == ENOENT || errno == EINVAL /* no name a file can have */ ? STATE_MISSING : STATE_UNREADABLE;
    return;
  }
  _fseeki64(f, 0, SEEK_END);
  int64_t size = _ftelli64(f);
  _fseeki64(f, 0, SEEK_SET);
  if (size > 0 && (in->owned = malloc((size_t)size)) && fread(in->owned, 1, (size_t)size, f) == (size_t)size) {
    in->data = in->owned;
    in->len = (size_t)size;
  } else {
    in->state = STATE_UNREADABLE;
  }
  fclose(f);
#else
  int fd = open(in->path, O_RDONLY | O_CLOEXEC);
  struct stat st;
  if (fd < 0) {
    in->state = errno == ENOENT || errno == ENOTDIR || errno == ENAMETOOLONG ? STATE_MISSING : STATE_UNREADABLE;
    return;
  }
  if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 0) {
    void *p = mmap(NULL, (size_t)st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    if (p != MAP_FAILED) {
      in->data = p;
      in->len = (size_t)st.st_size;
      in->mapped = 1;
    }
  }
  if (!in->mapped) in->state = STATE_UNREADABLE;
  close(fd);
#endif
}

static void drop_input(input_t *in) {
#ifndef _WIN32
  if (in->mapped) munmap((void *)in->data, in->len);
#endif
  free(in->owned);
  in->mapped = 0;
  in->owned = NULL;
}

/* setInks(path): where the CMYK profile is. */
static napi_value set_inks(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1], none;
  static input_t file;
  napi_get_undefined(env, &none);
  napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
  if (inks) return none;
  file.path = text_of(env, argv[0]);
  read_input(&file);
  inks_len = file.len;
  inks = file.data;
  return none;
}

static void write_file(job_t *job, const char *path, const uint8_t *data, size_t len) {
#ifdef _WIN32
  wchar_t wide[4096];
  FILE *f = MultiByteToWideChar(CP_UTF8, 0, path, -1, wide, 4096) ? _wfopen(wide, L"wb") : NULL;
#else
  FILE *f = fopen(path, "wb");
#endif
  if (!f) {
    snprintf(job->error, sizeof job->error, "%s: unable to open for write\nunix error: %s", path, strerror(errno));
    return;
  }
  size_t done = fwrite(data, 1, len, f);
  if (fclose(f) != 0 || done != len)
    snprintf(job->error, sizeof job->error, "%s: write error\nunix error: %s", path, strerror(errno));
}

static int is_slash(char c) {
#ifdef _WIN32
  if (c == '\\') return 1;
#endif
  return c == '/';
}

/* Makes every folder on the way to a file. */
static void make_folders(char *path) {
  for (char *p = path + 1; *p; p++) {
    if (!is_slash(*p)) continue;
    char was = *p;
    *p = 0;
#ifdef _WIN32
    wchar_t wide[4096];
    if (MultiByteToWideChar(CP_UTF8, 0, path, -1, wide, 4096)) CreateDirectoryW(wide, NULL);
#else
    mkdir(path, 0777);
#endif
    *p = was;
  }
}

/* Writes a list of files into the folder of out_path. Each is: length of the name (4 bytes), the
   name, length of the data (8 bytes), the data. A folder that can't be made shows when its file
   can't be opened. */
static void write_tree(job_t *job) {
  size_t folder = strlen(job->out_path), at = 0, last = 0;
  while (folder && !is_slash(job->out_path[folder - 1])) folder--;
  char *path = NULL;
  while (at + 4 <= job->data_len && !job->error[0]) {
    uint32_t name;
    uint64_t size;
    memcpy(&name, job->data + at, 4);
    at += 4;
    if (name > job->data_len - at || job->data_len - at - name < 8) break;
    char *next = malloc(folder + name + 1);
    if (!next) {
      snprintf(job->error, sizeof job->error, "Out of memory");
      break;
    }
    memcpy(next, job->out_path, folder);
    memcpy(next + folder, job->data + at, name);
    next[folder + name] = 0;
    at += name;
    memcpy(&size, job->data + at, 8);
    at += 8;
    size_t dir = folder + name;
    while (dir && !is_slash(next[dir - 1])) dir--;
    if (!path || dir != last || memcmp(path, next, dir) != 0) make_folders(next);
    free(path);
    path = next;
    last = dir;
    if (size > job->data_len - at) break;
    write_file(job, path, job->data + at, (size_t)size);
    at += (size_t)size;
  }
  free(path);
}

static uint8_t *room(size_t n) { return n ? malloc(n) : nothing; }
static void give_back(uint8_t *p) { if (p != nothing) free(p); }

/* Everything that can take time. Runs on a worker thread. */
static void do_job(job_t *job) {
  uint64_t *table = calloc(job->n_inputs ? job->n_inputs * 3 : 3, sizeof *table);
  uint8_t *joined = NULL;
  const uint8_t *aux = nothing;
  size_t aux_len = 0, at = 0;
  uint64_t out[5] = {0}, buffers = 0;
  if (!table) goto no_memory;
  for (uint32_t i = 0; i < job->n_inputs; i++) {
    read_input(&job->inputs[i]);
    table[i * 3] = (uint64_t)job->inputs[i].state;
    table[i * 3 + 1] = i ? aux_len : 0;
    table[i * 3 + 2] = job->inputs[i].len;
    if (i) aux_len += job->inputs[i].len;
  }
  if (job->n_inputs == 2) {
    if (aux_len) aux = job->inputs[1].data;
  } else if (aux_len) {
    if (!(joined = malloc(aux_len))) goto no_memory;
    for (uint32_t i = 1; i < job->n_inputs; i++) {
      if (job->inputs[i].len) memcpy(joined + at, job->inputs[i].data, job->inputs[i].len);
      at += job->inputs[i].len;
    }
    aux = joined;
  }
  input_t *first = job->n_inputs ? &job->inputs[0] : NULL;
  buffers = job->kind == 0 ? borrow_memory() : 0;
  int32_t status = engine_run(job->kind, crowd(), atomic_load(&threads_most), job->opts, job->opts_len, first && first->len ? first->data : nothing, first ? first->len : 0, aux, aux_len, table,
                              job->n_inputs ? job->n_inputs * 3 : 3, inks ? inks : nothing, inks_len, buffers, out, 5);
  // Asked at once: the next call into the engine forgets it.
  const char *why = status == 0 && engine_why ? engine_why() : NULL;
  if (status != 1) {
    snprintf(job->error, sizeof job->error, "The image could not be processed (engine status %d%s%s)", (int)status, why && *why ? ": " : "", why ? why : "");
  }
  if (status != 1) goto done;
  job->data_len = out[1];
  job->json_len = out[2];
  job->blobs_len = out[3];
  job->tree = (int)out[4];
  job->data = room(job->data_len);
  job->json = room(job->json_len);
  job->blobs = room(job->blobs_len);
  if (!job->data || !job->json || !job->blobs) goto no_memory;
  if (engine_take(out[0], buffers, job->data, job->data_len, job->json, job->json_len, job->blobs, job->blobs_len) != 1)
    snprintf(job->error, sizeof job->error, "The image could not be processed (lost answer)");
  else if (job->out_path && job->tree)
    write_tree(job);
  else if (job->out_path && job->data_len)
    write_file(job, job->out_path, job->data, job->data_len);
  goto done;
no_memory:
  snprintf(job->error, sizeof job->error, "Out of memory");
done:
  return_memory(buffers);
  for (uint32_t i = 0; i < job->n_inputs; i++) drop_input(&job->inputs[i]);
  free(table);
  free(joined);
}

static void execute(napi_env env, void *arg) {
  (void)env;
  atomic_fetch_sub(&waiting, 1);
  atomic_fetch_add(&working, 1);
  do_job(arg);
}

static void free_job(job_t *job) {
  for (uint32_t i = 0; i < job->n_inputs; i++) free(job->inputs[i].path);
  free(job->inputs);
  free(job->opts);
  free(job->out_path);
  give_back(job->data);
  give_back(job->json);
  give_back(job->blobs);
  free(job);
}

static void free_buffer(napi_env env, void *data, void *hint) {
  (void)env;
  (void)hint;
  free(data);
}

/* Hands memory over to JavaScript without a copy, where the runtime allows it. */
static napi_value to_buffer(napi_env env, uint8_t **data, size_t len) {
  napi_value v;
  if (len && napi_create_external_buffer(env, len, *data, free_buffer, NULL, &v) == napi_ok) {
    *data = nothing;
    return v;
  }
  void *copy;
  napi_create_buffer_copy(env, len, *data, &copy, &v);
  return v;
}

/* The arguments for JavaScript: error text or undefined, JSON, blobs, data. */
static void answer(napi_env env, job_t *job, napi_value argv[4]) {
  for (int i = 0; i < 4; i++) napi_get_undefined(env, &argv[i]);
  if (job->error[0]) {
    napi_create_string_utf8(env, job->error, NAPI_AUTO_LENGTH, &argv[0]);
    return;
  }
  napi_create_string_utf8(env, (const char *)job->json, job->json_len, &argv[1]);
  if (job->blobs_len) argv[2] = to_buffer(env, &job->blobs, job->blobs_len);
  if (job->out_path)
    napi_create_double(env, (double)job->data_len, &argv[3]);
  else if (job->data_len)
    argv[3] = to_buffer(env, &job->data, job->data_len);
}

static void complete(napi_env env, napi_status status, void *arg) {
  job_t *job = arg;
  napi_value argv[4], callback, self;
  atomic_fetch_sub(&working, 1);
  if (status != napi_ok && !job->error[0]) snprintf(job->error, sizeof job->error, "The job was cancelled");
  answer(env, job, argv);
  napi_get_reference_value(env, job->callback, &callback);
  napi_get_global(env, &self);
  napi_delete_reference(env, job->callback);
  napi_delete_reference(env, job->keep);
  napi_delete_async_work(env, job->work);
  free_job(job);
  napi_call_function(env, self, callback, 4, argv, NULL);
}

/* run(kind, options, inputs, outPath, callback). Without a callback it runs here and now and
   returns [error, json, blobs, data]. */
static napi_value run(napi_env env, napi_callback_info info) {
  size_t argc = 5;
  napi_value argv[5], none, name;
  napi_valuetype type;
  napi_get_undefined(env, &none);
  napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
  job_t *job = calloc(1, sizeof *job);
  if (!job) goto no_memory;
  job->data = job->json = job->blobs = nothing;
  void *opts;
  napi_get_value_uint32(env, argv[0], &job->kind);
  if (napi_get_buffer_info(env, argv[1], &opts, &job->opts_len) != napi_ok) {
    free_job(job);
    napi_throw_type_error(env, NULL, "options must be a buffer");
    return none;
  }
  /* The options are built in a buffer JavaScript uses again for the next job. */
  if (!(job->opts = malloc(job->opts_len + 1))) goto no_memory;
  memcpy(job->opts, opts, job->opts_len);
  uint32_t n = 0;
  napi_get_array_length(env, argv[2], &n);
  if (!(job->inputs = calloc(n + 1, sizeof *job->inputs))) goto no_memory;
  job->n_inputs = n;
  for (uint32_t i = 0; i < n; i++) {
    napi_value v;
    napi_get_element(env, argv[2], i, &v);
    napi_typeof(env, v, &type);
    if (type == napi_string) {
      job->inputs[i].path = text_of(env, v);
    } else {
      void *data = NULL;
      if (napi_get_buffer_info(env, v, &data, &job->inputs[i].len) != napi_ok) job->inputs[i].len = 0;
      job->inputs[i].data = data;
    }
  }
  napi_typeof(env, argv[3], &type);
  if (type == napi_string) job->out_path = text_of(env, argv[3]);
  napi_typeof(env, argv[4], &type);
  if (type != napi_function) {
    napi_value list, out[4];
    do_job(job);
    answer(env, job, out);
    free_job(job);
    napi_create_array_with_length(env, 4, &list);
    for (uint32_t i = 0; i < 4; i++) napi_set_element(env, list, i, out[i]);
    return list;
  }
  napi_create_reference(env, argv[2], 1, &job->keep);
  napi_create_reference(env, argv[4], 1, &job->callback);
  napi_create_string_utf8(env, "turboimg", NAPI_AUTO_LENGTH, &name);
  napi_create_async_work(env, NULL, name, execute, complete, job, &job->work);
  atomic_fetch_add(&waiting, 1);
  napi_queue_async_work(env, job->work);
  return none;
no_memory:
  if (job) free_job(job);
  napi_throw_error(env, NULL, "Out of memory");
  return none;
}

static napi_value counters(napi_env env, napi_callback_info info) {
  (void)info;
  napi_value o, v;
  napi_create_object(env, &o);
  napi_create_int32(env, atomic_load(&waiting), &v);
  napi_set_named_property(env, o, "queue", v);
  napi_create_int32(env, atomic_load(&working), &v);
  napi_set_named_property(env, o, "process", v);
  return o;
}

/* memory(most): how much finished jobs may leave for the next ones. Without `most` it only answers: how many
   bytes they hold now, and the most they ever held. */
static napi_value memory(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  double most;
  napi_value arg, o, v;
  napi_get_cb_info(env, info, &argc, &arg, NULL, NULL);
  if (argc && napi_get_value_double(env, arg, &most) == napi_ok && most >= 0) {
    atomic_store(&keep_most, (unsigned long long)most);
    for (int i = 0; i < SHELF && atomic_load(&kept) > most; i++) {
      uint64_t m = atomic_exchange(&shelf[i], 0);
      if (!m) continue;
      atomic_fetch_sub(&kept, engine_memory_trim(m, UINT64_MAX));
      engine_memory_drop(m);
    }
  }
  napi_create_object(env, &o);
  napi_create_double(env, (double)atomic_load(&kept), &v);
  napi_set_named_property(env, o, "current", v);
  napi_create_double(env, (double)atomic_load(&kept_high), &v);
  napi_set_named_property(env, o, "high", v);
  return o;
}

/* threads(most) */
static napi_value set_threads(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  uint32_t most;
  napi_value arg, none;
  napi_get_cb_info(env, info, &argc, &arg, NULL, NULL);
  if (argc && napi_get_value_uint32(env, arg, &most) == napi_ok) atomic_store(&threads_most, most);
  napi_get_undefined(env, &none);
  return none;
}

NAPI_MODULE_INIT() {
  napi_value f;
  const char *threads = getenv("UV_THREADPOOL_SIZE");
  if (threads && atoi(threads) > 0) slots = atoi(threads);
  if (!engine_run && !load_engine()) {
    napi_throw_error(env, "ERR_TURBOIMG_LOAD", load_error);
    return NULL;
  }
  napi_create_function(env, "run", NAPI_AUTO_LENGTH, run, NULL, &f);
  napi_set_named_property(env, exports, "run", f);
  napi_create_function(env, "setInks", NAPI_AUTO_LENGTH, set_inks, NULL, &f);
  napi_set_named_property(env, exports, "setInks", f);
  napi_create_function(env, "counters", NAPI_AUTO_LENGTH, counters, NULL, &f);
  napi_set_named_property(env, exports, "counters", f);
  napi_create_function(env, "memory", NAPI_AUTO_LENGTH, memory, NULL, &f);
  napi_set_named_property(env, exports, "memory", f);
  napi_create_function(env, "threads", NAPI_AUTO_LENGTH, set_threads, NULL, &f);
  napi_set_named_property(env, exports, "threads", f);
  return exports;
}
