import { computed } from '@angular/core';
import { patchState, signalStore, withComputed, withMethods, withState } from '@ngrx/signals';

export interface CommentItem {
  ref: string;
  author: string;
  text: string;
  hidden: boolean;
  isAdmin: boolean;
  createdAt: number;
  timeStr: string;
  parentRef: string | null;
}

interface DiscussionState {
  postRef: string;
  title: string;
  adminDisplayName: string;
  comments: CommentItem[];
  locked: boolean;
  enabled: boolean;
  isAdmin: boolean;
  loading: boolean;
  sending: boolean;
  hasMore: boolean;
  cursor: string | null;
  error: string;
  replyTarget: CommentItem | null;
  draft: string;
  pendingIdempotencyKey: string | null;
}

interface ApiComment {
  ref: string;
  author: string;
  text?: string;
  hidden?: boolean;
  isAdmin?: boolean;
  createdAt?: number;
  parentRef?: string | null;
}

interface DiscussionResponse {
  post?: { title?: string; locked?: boolean; commentEnabled?: boolean };
  adminDisplayName?: string;
  viewer?: { isAdmin?: boolean };
  comments?: ApiComment[];
  hasMore?: boolean;
}

const initialState: DiscussionState = {
  postRef: '', title: 'Comments', adminDisplayName: 'Channel Admin', comments: [], locked: false, enabled: true,
  isAdmin: false, loading: false, sending: false, hasMore: false, cursor: null,
  error: '', replyTarget: null, draft: '', pendingIdempotencyKey: null,
};

function messageFor(error: unknown): string {
  if (error instanceof Error && 'status' in error) {
    const status = (error as Error & { status: number }).status;
    if (status === 401) return 'Could not verify your Telegram session. Close and reopen this Mini App.';
    if (status === 403) return error.message || 'Access denied: you must be a member of the channel.';
  }
  return error instanceof Error ? error.message : 'Request failed.';
}

export const DiscussionStore = signalStore(
  { providedIn: 'root' },
  withState(initialState),
  withComputed((store) => ({
    total: computed(() => store.comments().length),
    topLevel: computed(() => store.comments().filter((comment) => !comment.parentRef)),
  })),
  withMethods((store) => {
    const twa = window.Telegram?.WebApp;
    const initData = twa?.initData ?? '';

    async function api<T>(path: string, method: string, body?: object): Promise<T> {
      const response = await fetch(path, {
        method,
        headers: { 'Content-Type': 'application/json', Authorization: `tma ${initData}` },
        body: body ? JSON.stringify(body) : undefined,
      });
      const json = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw Object.assign(new Error(json.error || 'Request failed.'), { status: response.status });
      }
      return json as T;
    }

    function toItem(comment: ApiComment): CommentItem {
      const createdAt = comment.createdAt ?? 0;
      return {
        ref: comment.ref, author: comment.author, text: comment.text ?? '',
        hidden: !!comment.hidden, isAdmin: !!comment.isAdmin, createdAt,
        timeStr: createdAt ? new Date(createdAt * 1000).toLocaleString() : '',
        parentRef: comment.parentRef ?? null,
      };
    }

    function mergeComments(incoming: ApiComment[]): void {
      const byRef = new Map(store.comments().map((comment) => [comment.ref, comment]));
      for (const comment of incoming) byRef.set(comment.ref, toItem(comment));
      patchState(store, { comments: [...byRef.values()].sort((a, b) => a.createdAt - b.createdAt) });
    }

    async function load(reset = false): Promise<void> {
      if (store.loading()) return;
      patchState(store, { loading: true, error: '', ...(reset ? { comments: [], cursor: null } : {}) });
      try {
        const url = new URL('/api/discussion', location.origin);
        url.searchParams.set('ref', store.postRef());
        url.searchParams.set('limit', '50');
        if (!reset && store.cursor()) url.searchParams.set('before', store.cursor()!);
        const data = await api<DiscussionResponse>(url.pathname + url.search, 'GET');
        const comments = data.comments ?? [];
        if (data.post) {
          patchState(store, {
            title: data.post.title || 'Comments', locked: !!data.post.locked,
            enabled: !!data.post.commentEnabled, isAdmin: !!data.viewer?.isAdmin,
            adminDisplayName: data.adminDisplayName || 'Channel Admin',
          });
        }
        mergeComments(comments);
        patchState(store, {
          hasMore: data.hasMore === true,
          cursor: comments.length ? `${comments[comments.length - 1].createdAt}:${comments[comments.length - 1].ref}` : store.cursor(),
        });
      } catch (error) {
        patchState(store, { error: messageFor(error) });
      } finally {
        patchState(store, { loading: false });
      }
    }

    return {
      async initialize(postRef: string): Promise<void> {
        patchState(store, { postRef });
        if (!postRef) {
          patchState(store, { error: "No discussion reference. Open this Mini App from a post's Comment button." });
          return;
        }
        await load(true);
      },
      load,
      setDraft(draft: string): void { patchState(store, { draft, error: '' }); },
      setReplyTarget(comment: CommentItem): void { patchState(store, { replyTarget: comment }); },
      cancelReply(): void { patchState(store, { replyTarget: null }); },
      async send(): Promise<void> {
        const text = store.draft().trim();
        if (!text || store.loading() || store.sending() || store.locked() || !store.enabled()) return;
        const idempotencyKey = store.pendingIdempotencyKey() || crypto.randomUUID();
        patchState(store, { sending: true, pendingIdempotencyKey: idempotencyKey, error: '' });
        try {
          const data = await api<{ comment?: ApiComment } & ApiComment>(
            `/api/discussion?ref=${encodeURIComponent(store.postRef())}`, 'POST',
            { text, parent_ref: store.replyTarget()?.ref ?? null, idempotency_key: idempotencyKey },
          );
          mergeComments([data.comment ?? data]);
          patchState(store, { draft: '', replyTarget: null, pendingIdempotencyKey: null });
        } catch (error) {
          patchState(store, { error: messageFor(error) });
        } finally {
          patchState(store, { sending: false });
        }
      },
      async moderate(comment: CommentItem, action: 'hide' | 'restore'): Promise<void> {
        if (!store.isAdmin()) return;
        try {
          await api('/api/moderate', 'POST', { comment_ref: comment.ref, action });
          patchState(store, {
            comments: store.comments().map((item) => item.ref === comment.ref
              ? { ...item, hidden: action === 'hide' } : item),
          });
        } catch (error) {
          patchState(store, { error: messageFor(error) });
        }
      },
    };
  }),
);
