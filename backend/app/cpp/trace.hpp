// Records what a C++ solution does, line by line. cpptrace.py inserts the calls; this file writes the snapshots.
#pragma once
#include "harness.hpp"
#include <csignal>
#include <fcntl.h>
#include <unistd.h>
// Fresh memory is zeroed and never reused, so reading half-built or deleted nodes cannot crash the recorder.
void* operator new(size_t n) { if (void* p = calloc(1, n ? n : 1)) return p; throw bad_alloc(); }
void operator delete(void*) noexcept {}
void operator delete(void*, size_t) noexcept {}
namespace hz {
constexpr size_t CAP = 1500, BYTES = 6000000, ITEMS = 64;
inline string steps;
inline size_t count_ = 0;
inline int fd = 1, depth = -1;
inline const char* fn = "";
inline map<const void*, int> ids;
inline int id(const void* p) { return ids.emplace(p, (int)ids.size() + 1).first->second; }
inline void say(const char* s) { size_t n = strlen(s); while (n) { ssize_t k = write(fd, s, n); if (k <= 0) return; s += k; n -= k; } }
/// Steps first, then how it ended. Uses only write(), so it is safe after a crash.
[[noreturn]] inline void finish(const char* tail) {
  say("{\"steps\":["); const char* s = steps.data(); size_t n = steps.size();
  while (n) { ssize_t k = write(fd, s, n); if (k <= 0) break; s += k; n -= k; }
  say("],"); say(tail); say("}"); _exit(0);
}
inline string quote(const string& s) { string r = "\""; char b[8]; for (unsigned char c : s) { if (c == '"' || c == '\\') { r += '\\'; r += (char)c; } else if (c < 32 || c > 126) { snprintf(b, 8, "\\u%04x", c); r += b; } else r += (char)c; } return r + '"'; }
[[noreturn]] inline void fail(const string& why) { cout.flush(); finish(("\"error\":" + quote(why)).c_str()); }
inline void crash(int sig) { finish(sig == SIGFPE ? "\"error\":\"Division by zero, or an integer overflow in a division.\"" : sig == SIGABRT ? "\"error\":\"The program aborted.\""
  : "\"error\":\"Crashed reading memory it does not own: an index out of range, a null pointer, or endless recursion.\""); }

template <class T> struct Never : false_type {};
template <class Q> struct Inner : Q { static const auto& of(const Q& q) { return q.*&Inner::c; } };
struct Fields;
template <class T> concept Ranged = requires(const T& t) { t.begin(); t.end(); };
template <class T> concept Mapped = Ranged<T> && requires { typename T::key_type; typename T::mapped_type; };
template <class T> concept Keyed = Ranged<T> && requires { typename T::key_type; };
template <class T> concept Adapter = requires { typename T::container_type; } && !Ranged<T>;
template <class T> concept Tupled = requires { tuple_size<T>::value; } && !Ranged<T>;
template <class T> concept Smart = requires(const T& t) { t.get(); *t; };
template <class T> struct IsOpt : false_type {};
template <class T> struct IsOpt<optional<T>> : true_type {};
struct Nil { template <class T> void operator()(const char*, const T&) const {} };
template <class T> concept Classy = is_class_v<T> && requires(const T& t, Nil n) { t.hz_fields(n); };
const string UNKNOWN = "\"?\"";
template <class T> string snap(const T& v, int d = 0);

template <class R> string items(const R& v, int d) { string r = "["; size_t n = 0; for (auto it = v.begin(); it != v.end() && n < ITEMS; ++it, ++n) { if (n) r += ','; r += snap<remove_cvref_t<typename R::value_type>>(*it, d + 1); } return r + "]"; }
inline string node(const ListNode* v, int d) { string r = "{\"$\":\"link\",\"nodes\":["; map<const ListNode*, int> seen; const ListNode* p = v;
  while (p && !seen.count(p) && seen.size() < ITEMS) { if (seen.size()) r += ','; seen.emplace(p, (int)seen.size()); r += "[" + to_string(id(p)) + "," + snap(p->val, d + 1) + "]"; p = p->next; }
  return r + "],\"cycle\":" + (p && seen.count(p) ? to_string(seen[p]) : "null") + "}"; }
inline string node(const TreeNode* n, int d) { return !n || d > 8 ? "null" : "[" + to_string(id(n)) + "," + snap(n->val, 1) + "," + node(n->left, d + 1) + "," + node(n->right, d + 1) + "]"; }

template <class T> string snap(const T& v, int d) {
  using U = remove_cv_t<T>;
  if (d > 5) return "\"…\"";
  if constexpr (is_same_v<U, bool>) return v ? "true" : "false";
  else if constexpr (is_same_v<U, char>) return quote(v ? string(1, v) : string());
  else if constexpr (is_enum_v<U>) return to_string((long long)v);
  else if constexpr (is_integral_v<U>) return to_string(v);
  else if constexpr (is_floating_point_v<U>) { if (isinf(v)) return v > 0 ? "\"∞\"" : "\"-∞\""; if (isnan(v)) return "\"not a number\""; ostringstream o; o << setprecision(8) << v; return o.str(); }
  else if constexpr (is_convertible_v<const U&, string_view> && !is_same_v<U, nullptr_t>) { if constexpr (is_pointer_v<U>) if (!v) return "null"; return quote(string(string_view(v))); }
  else if constexpr (is_same_v<U, ListNode>) return node(&v, d);
  else if constexpr (is_same_v<U, TreeNode>) return "{\"$\":\"tree\",\"root\":" + node(&v, 0) + "}";
  else if constexpr (is_array_v<U>) { string r = "["; size_t n = 0; for (auto& x : v) { if (n == ITEMS) break; if (n++) r += ','; r += snap(x, d + 1); } return r + "]"; }
  else if constexpr (is_pointer_v<U>) { using P = remove_cv_t<remove_pointer_t<U>>;
    if constexpr (is_same_v<P, ListNode>) return node(v, d);
    else if constexpr (is_same_v<P, TreeNode>) return "{\"$\":\"tree\",\"root\":" + node(v, 0) + "}";
    else if constexpr (is_function_v<P> || is_void_v<P>) return UNKNOWN;
    else if (!v) return "null";
    else if constexpr (Classy<P>) return snap(*v, d);
    else return UNKNOWN; }
  else if constexpr (is_same_v<U, nullptr_t>) return "null";
  else if constexpr (IsOpt<U>::value) return v ? snap(*v, d + 1) : "null";
  else if constexpr (Mapped<U>) { string r = "{\"$\":\"dict\",\"v\":["; size_t n = 0; for (auto& [k, x] : v) { if (n == ITEMS) break; if (n++) r += ','; r += "[" + snap(k, d + 1) + "," + snap(x, d + 1) + "]"; } return r + "]}"; }
  else if constexpr (Keyed<U>) return "{\"$\":\"set\",\"v\":" + items(v, d) + "}";
  else if constexpr (requires { v.pop_front(); } || Ranged<U>) { if constexpr (is_same_v<U, deque<typename U::value_type>>) return "{\"$\":\"deque\",\"v\":" + items(v, d) + "}"; else return items(v, d); }
  else if constexpr (Adapter<U>) {
    if constexpr (requires { v.front(); }) return "{\"$\":\"deque\",\"v\":" + items(Inner<U>::of(v), d) + "}";
    else if constexpr (requires { typename U::value_compare; }) { U q = v; string r = "{\"$\":\"deque\",\"v\":["; for (size_t n = 0; !q.empty() && n < ITEMS; n++) { if (n) r += ','; r += snap(q.top(), d + 1); q.pop(); } return r + "]}"; }  // in the order they would come out
    else return items(Inner<U>::of(v), d); }
  else if constexpr (Tupled<U>) { string r = "{\"$\":\"tuple\",\"v\":["; apply([&](auto&... x) { size_t n = 0; ((r += (n++ ? "," : "") + snap(x, d + 1)), ...); }, v); return r + "]}"; }
  else if constexpr (Smart<U>) return v ? snap(*v, d) : "null";
  else if constexpr (Classy<U>) { string r = "{\"$\":\"obj\",\"id\":" + to_string(id(&v)) + ",\"name\":" + quote(U::hz_name()) + ",\"v\":["; bool first = true;
    if (d < 3) v.hz_fields([&](const char* k, const auto& x) { string s = snap(x, d + 1); if (s == UNKNOWN) return; r += (first ? "[" : ",[") + quote(k) + "," + s + "]"; first = false; });
    return r + "]}"; }
  else return UNKNOWN;
}

/// Arrays whose size is only known while running: their type cannot be passed on, but a pointer and the sizes can.
template <class T> vector<remove_cv_t<T>> arr(T* p, size_t n) { return vector<remove_cv_t<T>>(p, p + min(n, ITEMS)); }
template <class T> vector<vector<remove_cv_t<T>>> grid(T* p, size_t n, size_t m) { vector<vector<remove_cv_t<T>>> r; for (size_t i = 0; i < min(n, ITEMS); i++) r.push_back(arr(p + i * m, m)); return r; }

struct Frame { const char* was; Frame(const char* f) : was(fn) { fn = f; depth++; } ~Frame() { fn = was; depth--; } };

template <class... A> string vars(const char* names, const A&... a) {
  string r = "{"; const char* p = names;
  auto one = [&](const auto& x) { const char* e = strchr(p, ','); string k = e ? string(p, e) : string(p); p = e ? e + 1 : p + k.size(); string s = snap(x); if (s != UNKNOWN) r += (r.size() > 1 ? "," : "") + quote(k) + ":" + s; };
  (one(a), ...); return r + "}";
}
inline void add(int line, const string& v, const string& extra = "") {
  if (count_ >= CAP || steps.size() > BYTES) { cout.flush(); finish("\"truncated\":true"); }
  string s = (count_++ ? ",{\"l\":" : "{\"l\":") + to_string(line) + ",\"f\":" + quote(fn) + ",\"d\":" + to_string(max(depth, 0)) + ",\"v\":" + v + extra + "}";
  steps += s;
}
template <class... A> void step(int line, const char* names, const A&... a) { add(line, vars(names, a...)); }
template <class T, class F> T ret(T v, int line, F now) { add(line, now(), ",\"r\":" + snap(v)); return v; }
[[noreturn]] inline void no_return() { fail(string(fn) + " reached its end without returning a value."); }

template <class F> void run(F f, int out) {
  fd = out; static char alt[65536]; stack_t st{}; st.ss_sp = alt; st.ss_size = sizeof alt; sigaltstack(&st, nullptr);
  for (int s : {SIGSEGV, SIGBUS, SIGFPE, SIGILL, SIGTRAP, SIGABRT}) { struct sigaction a{}; a.sa_handler = crash; a.sa_flags = SA_ONSTACK; sigaction(s, &a, nullptr); }
  try { ostringstream o; loop(f, 0, o); string r = o.str(); while (!r.empty() && r.back() == '\n') r.pop_back(); cout.flush(); finish(("\"result\":" + (r.empty() ? string("null") : r)).c_str()); }
  catch (const out_of_range&) { fail("Index or key out of range in .at() or a string call."); }
  catch (const exception& e) { fail(string("Threw an exception: ") + e.what()); }
}
}  // namespace hz
