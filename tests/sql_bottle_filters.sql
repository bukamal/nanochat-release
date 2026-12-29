\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000008'),
  ('00000000-0000-0000-0000-000000000009');
set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000008';
select public.set_country('SA','السعودية');
select public.throw_bottle_v2('كبسولة', 'العربية', 'آسيا', 'سفر', 24);
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000009';
select public.set_country('EG','مصر');
do $$ begin
  if exists(select 1 from public.pick_bottle_filtered('العربية','آسيا','سفر')) then
    raise exception 'future capsule should not be pickable';
  end if;
end $$;
reset role;
update public.bottles set release_at = now() - interval '1 minute' where body='كبسولة';
set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000009';
do $$ begin
  if not exists(select 1 from public.pick_bottle_filtered('العربية','آسيا','سفر') where language='العربية' and topic='سفر') then
    raise exception 'filtered bottle missing';
  end if;
end $$;
reset role;
commit;
