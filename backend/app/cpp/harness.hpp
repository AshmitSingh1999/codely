// Shared test harness: reads one JSON argument list per line, calls the solution, prints JSON.
#include <bits/stdc++.h>
#include <fstream>
#include <string_view>
using namespace std;
struct ListNode { int val; ListNode* next; ListNode(int v = 0, ListNode* n = nullptr) : val(v), next(n) {} };
struct TreeNode { int val; TreeNode *left, *right; TreeNode(int v = 0, TreeNode* l = nullptr, TreeNode* r = nullptr) : val(v), left(l), right(r) {} };
namespace hz {
struct In { string s; size_t i = 0;
  void ws() { while (i < s.size() && isspace((unsigned char)s[i])) i++; }
  bool eat(char c) { ws(); if (i < s.size() && s[i] == c) { i++; return true; } return false; }
  void need(char c) { if (!eat(c)) { cerr << "parse error: wanted " << c << " at " << i << " in " << s; exit(3); } }
  bool null() { ws(); if (s.compare(i, 4, "null") == 0) { i += 4; return true; } return false; } };
template <class T> struct Rd;
template <> struct Rd<long long> { static long long get(In& in) { in.ws(); size_t n; long long v = stoll(in.s.substr(in.i, 24), &n); in.i += n; return v; } };
template <> struct Rd<unsigned long long> { static unsigned long long get(In& in) { in.ws(); size_t n; auto v = stoull(in.s.substr(in.i, 24), &n); in.i += n; return v; } };
template <class T> requires (is_integral_v<T> && !is_same_v<T, bool> && !is_same_v<T, char>) struct Rd<T> { static T get(In& in) { if constexpr (is_unsigned_v<T>) return (T)Rd<unsigned long long>::get(in); else return (T)Rd<long long>::get(in); } };
template <> struct Rd<float>;
template <> struct Rd<double> { static double get(In& in) { in.ws(); size_t n; double v = stod(in.s.substr(in.i, 32), &n); in.i += n; return v; } };
template <> struct Rd<bool> { static bool get(In& in) { in.ws(); bool t = in.s[in.i] == 't'; in.i += t ? 4 : 5; return t; } };
template <> struct Rd<string> { static string get(In& in) { in.need('"'); string r; while (in.s[in.i] != '"') { if (in.s[in.i] != '\\') { r += in.s[in.i++]; continue; }
  char c = in.s[in.i + 1]; in.i += 2; if (c == 'u') { unsigned x = stoul(in.s.substr(in.i, 4), nullptr, 16); in.i += 4; if (x < 128) r += (char)x; else if (x < 2048) { r += (char)(192 | x >> 6); r += (char)(128 | (x & 63)); } else { r += (char)(224 | x >> 12); r += (char)(128 | (x >> 6 & 63)); r += (char)(128 | (x & 63)); } }
  else r += c == 'n' ? '\n' : c == 't' ? '\t' : c == 'r' ? '\r' : c == 'b' ? '\b' : c == 'f' ? '\f' : c; } in.i++; return r; } };
template <> struct Rd<float> { static float get(In& in) { return (float)Rd<double>::get(in); } };
template <> struct Rd<char> { static char get(In& in) { return Rd<string>::get(in)[0]; } };
template <class T> struct Rd<vector<T>> { static vector<T> get(In& in) { vector<T> r; in.need('['); if (in.eat(']')) return r; do r.push_back(Rd<T>::get(in)); while (in.eat(',')); in.need(']'); return r; } };
template <> struct Rd<ListNode*> { static ListNode* get(In& in) {
  if (in.null()) return nullptr;
  int pos = -1; vector<int> v; bool obj = in.eat('{');
  if (obj) { Rd<string>::get(in); in.need(':'); }
  v = Rd<vector<int>>::get(in);
  if (obj) { in.need(','); Rd<string>::get(in); in.need(':'); pos = Rd<int>::get(in); in.need('}'); }
  vector<ListNode*> n; for (int x : v) { n.push_back(new ListNode(x)); if (n.size() > 1) n[n.size() - 2]->next = n.back(); }
  if (pos >= 0) n.back()->next = n[pos];
  return n.empty() ? nullptr : n[0]; } };
template <> struct Rd<TreeNode*> { static TreeNode* get(In& in) {
  vector<TreeNode*> v; in.need('['); if (in.eat(']')) return nullptr;
  do { if (in.null()) v.push_back(nullptr); else v.push_back(new TreeNode(Rd<int>::get(in))); } while (in.eat(',')); in.need(']');
  size_t j = 1; for (size_t k = 0; k < v.size() && j < v.size(); k++) if (v[k]) { v[k]->left = v[j++]; if (j < v.size()) v[k]->right = v[j++]; }
  return v[0]; } };
template <class T> requires (is_integral_v<T> && !is_same_v<T, bool> && !is_same_v<T, char>) void put(ostream& o, T v) { o << +v; }
inline void put(ostream& o, bool v) { o << (v ? "true" : "false"); }
inline void put(ostream& o, double v) { if (isinf(v)) o << (v > 0 ? "\"inf\"" : "\"-inf\""); else if (isnan(v)) o << "\"nan\""; else o << setprecision(12) << v; }
inline void put(ostream& o, const string& s) { o << '"'; for (char c : s) { if ((unsigned char)c < 32) { char b[8]; snprintf(b, 8, "\\u%04x", c); o << b; continue; } if (c == '"' || c == '\\') o << '\\'; o << c; } o << '"'; }
inline void put(ostream& o, char c) { put(o, string(1, c)); }
inline void put(ostream& o, ListNode* n) { o << '['; set<ListNode*> seen; for (bool f = true; n && seen.insert(n).second; n = n->next, f = false) o << (f ? "" : ",") << n->val; o << ']'; }
inline void put(ostream& o, TreeNode* r) { vector<string> v; queue<TreeNode*> q; if (r) q.push(r);
  while (!q.empty()) { auto n = q.front(); q.pop(); v.push_back(n ? to_string(n->val) : "null"); if (n) { q.push(n->left); q.push(n->right); } }
  while (!v.empty() && v.back() == "null") v.pop_back(); o << '['; for (size_t i = 0; i < v.size(); i++) o << (i ? "," : "") << v[i]; o << ']'; }
template <class T> void put(ostream& o, const vector<T>& v) { o << '['; for (size_t i = 0; i < v.size(); i++) { if (i) o << ','; put(o, (T)v[i]); } o << ']'; }
template <class T> struct Ty { using type = T; };
template <class C, class R, class... A, class F> void feed(F f, ostream& o) {
  string line; while (getline(cin, line)) { if (line.empty()) continue; In in{line}; in.need('['); bool first = true;
    auto next = [&](auto tag) { if (!first) in.need(','); first = false; return Rd<typename decltype(tag)::type>::get(in); };
    tuple<decay_t<A>...> args{next(Ty<decay_t<A>>{})...};
    C obj; if constexpr (is_void_v<R>) { apply([&](auto&... a) { f(obj, a...); }, args); put(o, get<0>(args)); }
    else put(o, apply([&](auto&... a) -> R { return f(obj, a...); }, args));
    o << endl; } }
template <class C, class R, class... A> void loop(R (C::*f)(A...), int, ostream& o = cout) { feed<C, R, A...>([f](C& c, auto&... a) -> R { return (c.*f)(a...); }, o); }
template <class C, class R, class... A> void loop(R (C::*f)(A...) const, int, ostream& o = cout) { feed<C, R, A...>([f](C& c, auto&... a) -> R { return (c.*f)(a...); }, o); }
template <class R, class... A> void loop(R (*f)(A...), int, ostream& o = cout) { feed<int, R, A...>([f](int&, auto&... a) -> R { return f(a...); }, o); }
}  // namespace hz
