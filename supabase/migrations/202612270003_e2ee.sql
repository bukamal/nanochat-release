-- NanoChat 0.3: end-to-end encryption keys and larger opaque envelopes.
begin;

alter table public.profiles add column if not exists public_key text;
alter table public.envelopes drop constraint if exists envelopes_body_check;
alter table public.envelopes
  add constraint envelopes_body_check check (length(body) between 1 and 16000);

create or replace function public.send_message(message_id uuid, peer_id uuid, message_body text)
returns void
language plpgsql security definer set search_path = '' as $$
declare me uuid := public.require_user();
begin
  if not public.are_contacts(me,peer_id) then raise exception 'contact approval required'; end if;
  if message_body is null or length(trim(message_body)) not between 1 and 16000 then
    raise exception 'invalid message'; end if;
  perform pg_advisory_xact_lock(hashtextextended(me::text,0));
  -- Tombstones retain IDs through expiry so a retry after ACK cannot redeliver a message.
  if exists(select 1 from public.envelopes where id=message_id and sender_id=me
      and recipient_id=peer_id) then return; end if;
  if (select count(*) from public.envelopes where sender_id=me and
      created_at > now()-interval '1 minute') >= 30 then raise exception 'rate limit'; end if;
  insert into public.envelopes(id,sender_id,recipient_id,body)
    values(message_id,me,peer_id,trim(message_body));
end $$;

create or replace function public.set_public_key(new_key text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if new_key is null or length(new_key) <> 44 or new_key !~ '^[A-Za-z0-9+/]{43}=$' then
    raise exception 'invalid key';
  end if;
  update public.profiles set public_key = new_key where id = public.require_user();
end $$;

create or replace function public.get_public_key(peer_id uuid) returns text
language sql security definer set search_path = '' as $$
  select p.public_key from public.profiles p
  where p.id = peer_id
    and p.id <> public.require_user()
    and not public.is_blocked(public.require_user(), p.id);
$$;

revoke execute on function public.send_message(uuid, uuid, text), public.set_public_key(text),
  public.get_public_key(uuid) from public, anon, authenticated;
grant execute on function public.send_message(uuid, uuid, text), public.set_public_key(text),
  public.get_public_key(uuid) to authenticated;

commit;
