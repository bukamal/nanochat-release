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
select public.request_contact('00000000-0000-0000-0000-000000000001');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.respond_contact('00000000-0000-0000-0000-000000000002',true);
select public.create_media(
  '20000000-0000-0000-0000-000000000001',
  '00000000-0000-0000-0000-000000000002',
  '00000000-0000-0000-0000-000000000001/20000000-0000-0000-0000-000000000001.bin',
  1024, 'image/png', null
);
insert into storage.objects(id, bucket_id, name, owner) values (
  '30000000-0000-0000-0000-000000000001', 'nanochat-media',
  '00000000-0000-0000-0000-000000000001/20000000-0000-0000-0000-000000000001.bin',
  '00000000-0000-0000-0000-000000000001'
);
do $$ begin
  if not public.media_access('00000000-0000-0000-0000-000000000001/20000000-0000-0000-0000-000000000001.bin') then
    raise exception 'sender media access missing';
  end if;
end $$;

set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
do $$ begin
  if (select count(*) from storage.objects where name='00000000-0000-0000-0000-000000000001/20000000-0000-0000-0000-000000000001.bin') <> 1 then
    raise exception 'recipient cannot read media';
  end if;
end $$;

set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000003';
do $$ begin
  if exists(select 1 from storage.objects where name='00000000-0000-0000-0000-000000000001/20000000-0000-0000-0000-000000000001.bin') then
    raise exception 'media leaked to stranger';
  end if;
  begin
    perform public.create_media(
      '20000000-0000-0000-0000-000000000002',
      '00000000-0000-0000-0000-000000000002',
      '00000000-0000-0000-0000-000000000003/20000000-0000-0000-0000-000000000002.bin',
      1024, 'image/png', null
    );
    raise exception 'stranger created media';
  exception when others then
    if sqlerrm = 'stranger created media' then raise; end if;
  end;
end $$;

reset role;
insert into public.media(id, sender_id, recipient_id, storage_path, size_bytes, content_type, expires_at)
values (
  '20000000-0000-0000-0000-000000000003',
  '00000000-0000-0000-0000-000000000001',
  '00000000-0000-0000-0000-000000000002',
  '00000000-0000-0000-0000-000000000001/20000000-0000-0000-0000-000000000003.bin',
  10, 'text/plain', now() - interval '1 minute'
);
set local role service_role;
do $$ begin
  if (select count(*) from public.expired_media()) <> 1 then raise exception 'expired media missing'; end if;
  perform public.cleanup_expired();
end $$;
reset role;
do $$ begin
  if exists(select 1 from public.media where id='20000000-0000-0000-0000-000000000003') then
    raise exception 'expired media row survived cleanup';
  end if;
end $$;
rollback;
