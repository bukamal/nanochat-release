\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000001'),
  ('00000000-0000-0000-0000-000000000002'),
  ('00000000-0000-0000-0000-000000000003');

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.update_profile('Alice','alice',true);
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
select public.update_profile('Bob','bob',true);
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';

do $$ begin
  if (select count(*) from public.search_users('@bob'))<>1 then raise exception 'search failed'; end if;
  begin
    perform public.send_message('10000000-0000-0000-0000-000000000001',
      '00000000-0000-0000-0000-000000000002','not allowed');
    raise exception 'TEST: accepted unapproved contact';
  exception when raise_exception then
    if sqlerrm='TEST: accepted unapproved contact' then raise; end if;
  end;
end $$;
select public.request_contact('00000000-0000-0000-0000-000000000002');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
select public.respond_contact('00000000-0000-0000-0000-000000000001',true);
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.send_message('10000000-0000-0000-0000-000000000001',
  '00000000-0000-0000-0000-000000000002','hello');
select public.send_message('10000000-0000-0000-0000-000000000001',
  '00000000-0000-0000-0000-000000000002','hello');
select public.publish_story('friends only');
select public.throw_bottle('a message from the sea');

set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000003';
do $$ begin
  if exists(select 1 from public.inbox()) then raise exception 'cross-account inbox leak'; end if;
  if exists(select 1 from public.story_feed()) then raise exception 'story audience leak'; end if;
  begin
    perform 1 from public.envelopes;
    raise exception 'TEST: raw table readable';
  exception when insufficient_privilege then null; end;
  begin
    perform public.cleanup_expired();
    raise exception 'TEST: cleanup accessible';
  exception when insufficient_privilege then null; end;
end $$;

set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
do $$ begin
  if (select count(*) from public.inbox())<>1 then raise exception 'delivery or dedup failed'; end if;
  if (select count(*) from public.story_feed())<>1 then raise exception 'friend story missing'; end if;
  if (select count(*) from public.pick_bottle())<>1 then raise exception 'bottle claim failed'; end if;
  if exists(select 1 from public.pick_bottle()) then raise exception 'bottle claimed twice'; end if;
end $$;
select public.ack_message('10000000-0000-0000-0000-000000000001');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.send_message('10000000-0000-0000-0000-000000000001',
  '00000000-0000-0000-0000-000000000002','hello');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
do $$ begin
  if exists(select 1 from public.inbox()) then raise exception 'ACK replay redelivery'; end if;
end $$;
select public.block_user('00000000-0000-0000-0000-000000000001');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
do $$ begin
  begin
    perform public.send_message('10000000-0000-0000-0000-000000000002',
      '00000000-0000-0000-0000-000000000002','blocked');
    raise exception 'TEST: block bypassed';
  exception when raise_exception then
    if sqlerrm='TEST: block bypassed' then raise; end if;
  end;
end $$;
reset role;
do $$ begin
  if exists(select 1 from public.envelopes where body is not null) then
    raise exception 'ACK failed to erase content'; end if;
end $$;
rollback;
