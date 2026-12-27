(() => {
  const EL = id => document.getElementById(id);
  const twa = window.Telegram && window.Telegram.WebApp;
  const initData = twa ? twa.initData : "";
  const startParam = twa ? (twa.initDataUnsafe && twa.initDataUnsafe.start_param || "") : (new URLSearchParams(location.search).get("startapp") || "");
  const MAX_LEN = 1000;

  let postRef = "";
  let commentsLocked = false;
  let commentsEnabled = true;
  let viewerIsAdmin = false;
  let adminDisplayName = "Channel Admin";
  let viewerDisplayName = "Member";
  let cursor = null;
  let hasMore = false;
  let loading = false;
  let sending = false;
  let pendingIdempotencyKey = null;
  const commentsByRef = new Map();
  const childrenByParent = new Map();
  const topLevelRefs = [];

  function escText(node, text) { node.textContent = text; } // safe: never innerHTML with user content

  function api(path, method, body) {
    const headers = { "Content-Type": "application/json", "Authorization": "tma " + initData };
    return fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined })
      .then(async r => { const json = await r.json().catch(() => ({})); if (!r.ok) throw Object.assign(new Error(json.error || "request failed"), { status: r.status }); return json; });
  }

  function showError(msg) {
    const box = EL("errorBox"); const msgE = EL("errorMsg");
    msgE.textContent = msg || "";
    box.style.display = "block";
  }
  function hideError() { EL("errorBox").style.display = "none"; }

  function render() {
    const list = EL("commentsList");
    list.innerHTML = "";
    let anyVisible = false;
    for (const ref of topLevelRefs) {
      const c = commentsByRef.get(ref);
      if (!c) continue;
      anyVisible = true;
      list.appendChild(commentElement(c));
      const kids = (childrenByParent.get(ref) || []).slice().sort((a, b) => a.created_at - b.created_at);
      if (kids.length) {
        const wrap = document.createElement("div"); wrap.className = "replies";
        for (const k of kids) wrap.appendChild(commentElement(k, true));
        list.appendChild(wrap);
      }
    }
    EL("emptyState").style.display = anyVisible ? "none" : "block";
    EL("lockState").style.display = commentsLocked ? "block" : "none";
    EL("disabledState").style.display = !commentsLocked && !commentsEnabled ? "block" : "none";
    EL("input").disabled = commentsLocked || !commentsEnabled;
    EL("btnLoadMore").style.display = hasMore && !loading ? "block" : "none";
    EL("countdown").textContent = `${EL("input").value.length}/${MAX_LEN}`;
    const total = topLevelRefs.length + [...childrenByParent.values()].reduce((a,b)=>a+b.length,0);
    EL("commentCount").textContent = `${total} comment${total !== 1 && "" || "s"}`;
  }

  function commentElement(c, isReply = false) {
    const div = document.createElement("div");
    div.className = "comment" + (c.hidden ? " hidden" : "") + (isReply ? " reply" : "");
    const meta = document.createElement("div"); meta.className = "meta";
    const author = document.createElement("span"); author.className = "author";
    escText(author, c.author);
    meta.appendChild(author);
    if (c.isAdmin) {
      const badge = document.createElement("span"); badge.className = "admin-badge"; escText(badge, "Admin");
      const name = document.createElement("span"); name.className = "admin-name"; escText(name, adminDisplayName);
      meta.appendChild(badge); meta.appendChild(name);
    }
    const time = document.createElement("span"); time.className = "time";
    escText(time, c.timeStr);
    meta.appendChild(time);
    div.appendChild(meta);

    const text = document.createElement("div"); text.className = "text";
    if (c.hidden) { escText(text, "Comment removed by admin"); text.classList.add("tombstone"); }
    else { escText(text, c.text); }
    div.appendChild(text);

    if (!isReply && !c.hidden && !commentsLocked && commentsEnabled) {
      const rep = document.createElement("button"); rep.className = "secondary"; escText(rep, "Reply");
      rep.onclick = () => { EL("input").placeholder = "Replying to " + c.author + "…"; window.parentRefToReply = c.ref; EL("input").focus(); };
      div.appendChild(rep);
    }
    if (viewerIsAdmin && !c.hidden) {
      const act = document.createElement("button"); act.className = "admin"; escText(act, "Hide");
      act.onclick = () => moderate(c.ref, "hide");
      div.appendChild(act);
    }
    if (viewerIsAdmin && c.hidden) {
      const act = document.createElement("button"); act.className = "admin"; escText(act, "Restore");
      act.onclick = () => moderate(c.ref, "restore");
      div.appendChild(act);
    }
    return div;
  }

  async function load() {
    if (loading) return;
    loading = true;
    try {
      const url = new URL("/api/discussion", location.origin);
      url.searchParams.set("ref", postRef);
      if (cursor) url.searchParams.set("before", cursor);
      url.searchParams.set("limit", "50");
      const data = await api(url.pathname + url.search, "GET");
      if (data.post) {
        commentsLocked = !!data.post.locked;
        commentsEnabled = !!data.post.commentEnabled;
        viewerIsAdmin = !!(data.viewer && data.viewer.isAdmin);
        adminDisplayName = data.adminDisplayName || "Channel Admin";
        viewerDisplayName = data.viewer && data.viewer.displayName || viewerDisplayName;
        EL("title").textContent = data.post.title || "Comments";
        EL("postTitle").textContent = data.post.title || "";
      }
      for (const c of (data.comments || [])) addComment(c);
      hasMore = data.hasMore === true;
      cursor = data.comments && data.comments.length ? `${data.comments[data.comments.length - 1].createdAt}:${data.comments[data.comments.length - 1].ref}` : cursor;
      render();
    } catch (e) {
      if (e.status === 401) showError("Could not verify your Telegram session. Close and reopen this Mini App.");
      else if (e.status === 403) showError("Access denied: you must be a member of the channel.");
      else showError(e.message || "Failed to load comments.");
    } finally {
      loading = false;
    }
  }

  function addComment(c) {
    const timeStr = c.createdAt ? new Date(c.createdAt * 1000).toLocaleString() : "";
    const entry = {
      ref: c.ref, author: c.author, text: c.text || "", hidden: !!c.hidden,
      isAdmin: !!c.isAdmin, created_at: c.createdAt, timeStr,
      parent_ref: c.parentRef || null,
    };
    commentsByRef.set(entry.ref, entry);
    if (entry.parent_ref) {
      const children = childrenByParent.get(entry.parent_ref) || [];
      children.push(entry);
      childrenByParent.set(entry.parent_ref, children);
    } else {
      topLevelRefs.push(entry.ref);
      topLevelRefs.sort((a, b) => commentsByRef.get(a).created_at - commentsByRef.get(b).created_at);
    }
  }

  async function send() {
    const input = EL("input");
    const text = input.value.trim();
    if (!text || loading || sending || commentsLocked || !commentsEnabled) return;
    const parentRef = window.parentRefToReply || null;
    pendingIdempotencyKey = pendingIdempotencyKey || crypto.randomUUID();
    sending = true;
    EL("btnSend").disabled = true;
    try {
      const data = await api("/api/discussion?ref=" + encodeURIComponent(postRef), "POST", {
        text, parent_ref: parentRef, idempotency_key: pendingIdempotencyKey,
      });
      addComment(data.comment || data);
      input.value = "";
      pendingIdempotencyKey = null;
      window.parentRefToReply = null;
      EL("input").placeholder = "Write a comment…";
      render();
    } catch (e) {
      showError(e.status === 403 ? (e.message || "Cannot post here.") : (e.message || "Failed to send comment."));
    } finally {
      sending = false;
      EL("btnSend").disabled = false;
    }
  }

  async function moderate(ref, action) {
    if (!viewerIsAdmin) return;
    try {
      await api("/api/moderate", "POST", { comment_ref: ref, action });
      const c = commentsByRef.get(ref);
      if (c) c.hidden = action === "hide";
      render();
    } catch (e) { showError(e.message || "Moderation failed."); }
  }

  EL("btnSend").onclick = send;
  EL("input").addEventListener("input", () => { EL("countdown").textContent = `${EL("input").value.length}/${MAX_LEN}`; hideError(); });
  EL("input").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  EL("btnLoadMore").onclick = load;
  EL("btnBack").onclick = () => { twa ? twa.close() : history.back(); };

  postRef = startParam;
  if (!postRef) showError("No discussion reference. Open this Mini App from a post's Comment button.");
  else load();

  // Telegram Web App readiness.
  if (twa) { try { twa.expand(); twa.ready(); } catch (_) {} }
})();
