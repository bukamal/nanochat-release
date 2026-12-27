-- NanoChat 0.3.7: private typing indicator events between accepted contacts.
begin;

create or replace function public.send_typing(peer_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
begin
  if me = peer_id
     or not public.are_contacts(me, peer_id)
     or public.is_blocked(me, peer_id)
     or public.is_blocked(peer_id, me) then
    raise exception 'not allowed';
  end if;
  begin
    perform realtime.send(
      payload => jsonb_build_object('from', me),
      event => 'typing',
      topic => 'nanochat:' || peer_id::text,
      private => true
    );
  exception when others then
    null;
  end;
end $$;

revoke execute on function public.send_typing(uuid) from public, anon, authenticated;
grant execute on function public.send_typing(uuid) to authenticated;

commit;
