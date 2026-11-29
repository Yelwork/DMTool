/**
 * 本機 RTDB／Auth 後備：只喺 Firebase SDK／CDN 完全載入唔到時用。
 * 同裝置多分頁可同步；跨手機／瀏覽器唔通——唔好喺雲端 SDK 仍可用時覆蓋 firebase。
 */
(function (global) {
  const STORE_KEY = "dmtool_local_rtdb_v1";
  const UID_KEY = "dmtool_local_uid";
  const TS = { ".sv": "timestamp" };

  function createLocalFirebase() {
    let root = {};
    try {
      root = JSON.parse(localStorage.getItem(STORE_KEY) || "{}") || {};
    } catch (_) {
      root = {};
    }

    const listeners = new Map();
    // sessionStorage：每個分頁獨立玩家身分；localStorage 仍共享房況資料
    let uid = null;
    try {
      uid = sessionStorage.getItem(UID_KEY);
      if (!uid) {
        uid = "u_" + Math.random().toString(36).slice(2, 12);
        sessionStorage.setItem(UID_KEY, uid);
      }
    } catch (_) {
      uid = localStorage.getItem(UID_KEY);
      if (!uid) {
        uid = "u_" + Math.random().toString(36).slice(2, 12);
        localStorage.setItem(UID_KEY, uid);
      }
    }

    function persist() {
      try {
        localStorage.setItem(STORE_KEY, JSON.stringify(root));
      } catch (_) {
        /* quota */
      }
    }

    function splitPath(path) {
      return String(path || "")
        .replace(/^\/+|\/+$/g, "")
        .split("/")
        .filter(Boolean);
    }

    function getAt(parts) {
      let cur = root;
      for (const p of parts) {
        if (cur == null || typeof cur !== "object") return null;
        cur = cur[p];
      }
      return cur === undefined ? null : cur;
    }

    function setAt(parts, value) {
      if (!parts.length) {
        root = value && typeof value === "object" ? value : {};
        return;
      }
      let cur = root;
      for (let i = 0; i < parts.length - 1; i++) {
        const p = parts[i];
        if (!cur[p] || typeof cur[p] !== "object") cur[p] = {};
        cur = cur[p];
      }
      const last = parts[parts.length - 1];
      if (value === null) delete cur[last];
      else cur[last] = value;
    }

    function deepMerge(target, patch) {
      const out =
        target && typeof target === "object" && !Array.isArray(target) ? { ...target } : {};
      Object.keys(patch || {}).forEach((k) => {
        const v = patch[k];
        if (v === null) delete out[k];
        else if (v && typeof v === "object" && !Array.isArray(v) && v[".sv"] === "timestamp")
          out[k] = Date.now();
        else out[k] = v;
      });
      return out;
    }

    function replaceSv(val) {
      if (val && typeof val === "object" && val[".sv"] === "timestamp") return Date.now();
      if (Array.isArray(val)) return val.map(replaceSv);
      if (val && typeof val === "object") {
        const o = {};
        Object.keys(val).forEach((k) => {
          o[k] = replaceSv(val[k]);
        });
        return o;
      }
      return val;
    }

    function notify(path) {
      listeners.forEach((set, listenPath) => {
        const related =
          listenPath === "" ||
          path === listenPath ||
          path.startsWith(listenPath + "/") ||
          listenPath.startsWith(path + "/") ||
          listenPath === ".info/connected";
        if (!related) return;
        const lp = splitPath(listenPath);
        const val = listenPath === ".info/connected" ? true : getAt(lp);
        set.forEach((fn) => {
          try {
            fn({
              val: () => val,
              exists: () => val != null,
              forEach: (cb) => {
                if (val && typeof val === "object" && !Array.isArray(val)) {
                  Object.keys(val).forEach((k) => cb({ key: k, val: () => val[k] }));
                }
              },
            });
          } catch (_) {
            /* ignore */
          }
        });
      });
    }

    function Ref(path) {
      this.path = String(path || "").replace(/^\/+|\/+$/g, "");
    }
    Ref.prototype.child = function (c) {
      return new Ref(this.path ? this.path + "/" + c : c);
    };
    Ref.prototype.push = function () {
      const id = "p" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
      return this.child(id);
    };
    Ref.prototype.on = function (event, cb) {
      if (!listeners.has(this.path)) listeners.set(this.path, new Set());
      listeners.get(this.path).add(cb);
      const val = this.path === ".info/connected" ? true : getAt(splitPath(this.path));
      try {
        cb({
          val: () => val,
          exists: () => val != null,
          forEach: (fn) => {
            if (val && typeof val === "object") {
              Object.keys(val).forEach((k) => fn({ key: k, val: () => val[k] }));
            }
          },
        });
      } catch (_) {}
      return cb;
    };
    Ref.prototype.off = function (event, cb) {
      const set = listeners.get(this.path);
      if (!set) return;
      if (cb) set.delete(cb);
      else set.clear();
    };
    Ref.prototype.once = function () {
      const val = this.path === ".info/connected" ? true : getAt(splitPath(this.path));
      return Promise.resolve({
        val: () => val,
        exists: () => val != null,
        forEach: (fn) => {
          if (val && typeof val === "object") {
            Object.keys(val).forEach((k) => fn({ key: k, val: () => val[k] }));
          }
        },
      });
    };
    Ref.prototype.set = function (value) {
      setAt(splitPath(this.path), replaceSv(value));
      persist();
      notify(this.path);
      return Promise.resolve();
    };
    Ref.prototype.update = function (patch) {
      const parts = splitPath(this.path);
      const cur = getAt(parts);
      const next = deepMerge(cur && typeof cur === "object" ? cur : {}, replaceSv(patch));
      setAt(parts, next);
      persist();
      notify(this.path);
      return Promise.resolve();
    };
    Ref.prototype.remove = function () {
      return this.set(null);
    };
    Ref.prototype.transaction = function (fn) {
      const parts = splitPath(this.path);
      const cur = getAt(parts);
      const clone = cur == null ? null : JSON.parse(JSON.stringify(cur));
      const next = fn(clone);
      if (next === undefined)
        return Promise.resolve({ committed: false, snapshot: { val: () => cur } });
      setAt(parts, replaceSv(next));
      persist();
      notify(this.path);
      return Promise.resolve({ committed: true, snapshot: { val: () => getAt(parts) } });
    };
    Ref.prototype.onDisconnect = function () {
      return {
        remove: () => Promise.resolve(),
        set: () => Promise.resolve(),
        update: () => Promise.resolve(),
        cancel: () => Promise.resolve(),
      };
    };

    global.addEventListener("storage", (ev) => {
      if (ev.key !== STORE_KEY) return;
      try {
        root = JSON.parse(ev.newValue || "{}") || {};
      } catch (_) {
        return;
      }
      listeners.forEach((_, path) => notify(path));
    });

    const authApi = {
      currentUser: { uid },
      signInAnonymously() {
        if (!this.currentUser) this.currentUser = { uid };
        return Promise.resolve({ user: this.currentUser });
      },
      signOut() {
        this.currentUser = null;
        return Promise.resolve();
      },
      onAuthStateChanged(cb) {
        cb(this.currentUser);
        return () => {};
      },
    };

    const databaseFn = function () {
      return {
        ref: (p) => new Ref(p || ""),
        ServerValue: { TIMESTAMP: TS },
      };
    };
    databaseFn.ServerValue = { TIMESTAMP: TS };

    return {
      apps: [{ name: "[DEFAULT]" }],
      initializeApp() {
        if (!this.apps.length) this.apps.push({ name: "[DEFAULT]" });
        return this.apps[0];
      },
      auth() {
        return authApi;
      },
      database: databaseFn,
    };
  }

  function install(target) {
    const g = target || global;
    g.firebase = createLocalFirebase();
    g.__DMTOOL_LOCAL_RTDB__ = true;
    return g.firebase;
  }

  global.DmtoolLocalRtdb = { install };

  // 無 Firebase SDK 時直接用本機（Cursor hosted 包）
  if (!global.firebase || global.__DMTOOL_FORCE_LOCAL_RTDB__) {
    install(global);
  }
})(typeof window !== "undefined" ? window : globalThis);
