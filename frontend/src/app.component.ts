import { Component, inject } from '@angular/core';
import { CommentItem, DiscussionStore } from './discussion.store';

@Component({
  selector: 'comments-app',
  standalone: true,
  template: `
    <header>
      <button class="back" type="button" aria-label="Back" (click)="goBack()">&#8592;</button>
      <h1>{{ store.title() }}</h1>
    </header>
    <main>
      <p class="count">{{ store.total() }} {{ store.total() === 1 ? 'comment' : 'comments' }}</p>
      @if (store.error()) {
        <div class="error" role="alert">{{ store.error() }}</div>
      }
      @for (comment of store.topLevel(); track comment.ref) {
        <article class="comment" [class.hidden]="comment.hidden">
          <div class="meta">
            <span class="author">{{ comment.author }}</span>
            @if (comment.isAdmin) {
              <span class="admin-badge">Admin</span><span class="admin-name">{{ store.adminDisplayName() }}</span>
            }
            <span class="time">{{ comment.timeStr }}</span>
          </div>
          <div class="text" [class.tombstone]="comment.hidden">
            {{ comment.hidden ? 'Comment removed by admin' : comment.text }}
          </div>
          @if (!comment.hidden && !store.locked() && store.enabled()) {
            <button class="secondary" type="button" (click)="store.setReplyTarget(comment)">Reply</button>
          }
          @if (store.isAdmin()) {
            <button class="admin" type="button" (click)="store.moderate(comment, comment.hidden ? 'restore' : 'hide')">
              {{ comment.hidden ? 'Restore' : 'Hide' }}
            </button>
          }
          @for (reply of repliesFor(comment.ref); track reply.ref) {
            <article class="comment reply" [class.hidden]="reply.hidden">
              <div class="meta">
                <span class="author">{{ reply.author }}</span>
                @if (reply.isAdmin) {
                  <span class="admin-badge">Admin</span><span class="admin-name">{{ store.adminDisplayName() }}</span>
                }
                <span class="time">{{ reply.timeStr }}</span>
              </div>
              <div class="text" [class.tombstone]="reply.hidden">
                {{ reply.hidden ? 'Comment removed by admin' : reply.text }}
              </div>
              @if (store.isAdmin()) {
                <button class="admin" type="button" (click)="store.moderate(reply, reply.hidden ? 'restore' : 'hide')">
                  {{ reply.hidden ? 'Restore' : 'Hide' }}
                </button>
              }
            </article>
          }
          @if (store.replyTarget()?.ref === comment.ref) {
            <div class="reply-composer">
              <textarea [attr.aria-label]="'Reply to ' + comment.author" [placeholder]="placeholder" maxlength="1000"
                [value]="store.draft()" [disabled]="store.locked() || !store.enabled()"
                (input)="draftChanged($event)" (keydown.enter)="enterToSend($event)"></textarea>
              <div class="reply-actions">
                <span class="countdown">{{ store.draft().length }}/1000</span>
                <button class="secondary" type="button" (click)="store.cancelReply()">Cancel</button>
                <button class="primary" type="button" [disabled]="store.sending() || store.locked() || !store.enabled()"
                  (click)="store.send()">{{ store.sending() ? 'Sending…' : 'Reply' }}</button>
              </div>
            </div>
          }
        </article>
      } @empty {
        @if (!store.loading() && !store.locked() && store.enabled()) {
          <div class="empty">No comments yet. Be the first!</div>
        }
      }
      @if (store.locked()) {
        <div class="lock">Discussion is locked.</div>
      } @else if (!store.enabled()) {
        <div class="lock">Comments are disabled for this post.</div>
      }
      @if (!store.replyTarget()) {
        <div class="row">
          <textarea aria-label="Write a comment" placeholder="Write a comment…" maxlength="1000"
            [value]="store.draft()" [disabled]="store.locked() || !store.enabled()"
            (input)="draftChanged($event)" (keydown.enter)="enterToSend($event)"></textarea>
          <button class="primary" type="button" [disabled]="store.sending() || store.locked() || !store.enabled()"
            (click)="store.send()">{{ store.sending() ? 'Sending…' : 'Send' }}</button>
        </div>
        <div class="countdown">{{ store.draft().length }}/1000</div>
      }
      @if (store.hasMore()) {
        <button class="secondary load-more" type="button" [disabled]="store.loading()"
          (click)="store.load()">{{ store.loading() ? 'Loading…' : 'Load more' }}</button>
      }
    </main>
  `,
  providers: [DiscussionStore],
})
export class AppComponent {
  readonly store = inject(DiscussionStore);
  private readonly telegram = window.Telegram?.WebApp;

  constructor() {
    const startParam = this.telegram?.initDataUnsafe?.start_param
      || new URLSearchParams(location.search).get('startapp') || '';
    void this.store.initialize(startParam);
    try { this.telegram?.expand(); this.telegram?.ready(); } catch { /* Telegram SDK may not be available in a browser preview. */ }
  }

  get placeholder(): string {
    const reply = this.store.replyTarget();
    return reply ? `Replying to ${reply.author}…` : 'Write a comment…';
  }

  repliesFor(parentRef: string): CommentItem[] {
    return this.store.comments().filter((comment) => comment.parentRef === parentRef)
      .sort((a, b) => a.createdAt - b.createdAt);
  }

  draftChanged(event: Event): void {
    this.store.setDraft((event.target as HTMLTextAreaElement).value);
  }

  enterToSend(event: Event): void {
    const keyboardEvent = event as KeyboardEvent;
    if (!keyboardEvent.shiftKey) {
      keyboardEvent.preventDefault();
      void this.store.send();
    }
  }

  goBack(): void {
    if (this.telegram) this.telegram.close();
    else history.back();
  }
}
