-- NanoChat 0.3.6: private Realtime Broadcast notifications for new envelopes.
begin;

drop policy if exists "nanochat_receive_own_events" on "realtime"."messages";
create policy "nanochat_receive_own_events"
on "realtime"."messages"
for select
to authenticated
using (
  (select realtime.topic()) = 'nanochat:' || auth.uid()::text
  and realtime.messages.extension = 'broadcast'
);

create or replace function public.notify_envelope() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  begin
    perform realtime.send(
      payload => jsonb_build_object(
        'id', new.id,
        'sender_id', new.sender_id,
        'created_at', new.created_at
      ),
      event => 'new_message',
      topic => 'nanochat:' || new.recipient_id::text,
      private => true
    );
  exception when others then
    null;
  end;
  return new;
end $$;

drop trigger if exists nanochat_envelope_notify on public.envelopes;
create trigger nanochat_envelope_notify
after insert on public.envelopes
for each row execute function public.notify_envelope();

revoke execute on function public.notify_envelope() from public, anon, authenticated;

commit;
