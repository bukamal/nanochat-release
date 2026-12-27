\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000001'),
  ('00000000-0000-0000-0000-000000000002'),
  ('00000000-0000-0000-0000-000000000003');

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.update_profile('Alice','alice',true);
select public.set_public_key('AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
select public.update_profile('Bob','bob',true);
do $$ begin
  if (select public.get_public_key('00000000-0000-0000-0000-000000000001'))
      is distinct from 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=' then
    raise exception 'public key fetch failed';
  end if;
  if public.get_public_key('00000000-0000-0000-0000-000000000002') is not null then
    raise exception 'self key returned';
  end if;
  begin
    perform public.set_public_key('not-a-key');
    raise exception 'TEST: invalid key accepted';
  exception when raise_exception then
    if sqlerrm = 'TEST: invalid key accepted' then raise; end if;
  end;
end $$;
select public.request_contact('00000000-0000-0000-0000-000000000001');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.respond_contact('00000000-0000-0000-0000-000000000002', true);
select public.send_message('10000000-0000-0000-0000-000000000010',
  '00000000-0000-0000-0000-000000000002', repeat('A', 16000));
do $$ begin
  begin
    perform public.send_message('10000000-0000-0000-0000-000000000011',
      '00000000-0000-0000-0000-000000000002', repeat('A', 16001));
    raise exception 'TEST: oversized message accepted';
  exception when raise_exception then
    if sqlerrm = 'TEST: oversized message accepted' then raise; end if;
  end;
end $$;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
do $$ begin
  if (select length(body) from public.inbox() where id='10000000-0000-0000-0000-000000000010') <> 16000 then
    raise exception 'encrypted envelope lost';
  end if;
end $$;
select public.block_user('00000000-0000-0000-0000-000000000001');
do $$ begin
  if public.get_public_key('00000000-0000-0000-0000-000000000001') is not null then
    raise exception 'blocked peer key leaked';
  end if;
end $$;
rollback;
