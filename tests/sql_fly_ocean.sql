\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000004'),
  ('00000000-0000-0000-0000-000000000005');
set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000004';
select public.update_profile('Sara','sara',true);
select public.set_country('SA','السعودية');
select public.trip_start('العربية','سفر','أوروبا');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000005';
select public.update_profile('Omar','omar',true);
select public.set_country('EG','مصر');
select public.trip_start('العربية','','أوروبا');
do $$ begin
  if not exists(select 1 from public.trip_status() where country_code='SA' and country_name='السعودية') then
    raise exception 'trip status missing partner country';
  end if;
  if not exists(select 1 from public.contact_list() where id='00000000-0000-0000-0000-000000000004' and status='accepted') then
    raise exception 'trip did not create contact';
  end if;
end $$;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000004';
do $$ begin
  if not exists(select 1 from public.trip_status() where country_code='EG') then
    raise exception 'first side did not see the same session';
  end if;
end $$;
select public.trip_end((select session_id from public.trip_status()));
select public.throw_bottle('رسالة من السعودية');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000005';
do $$ begin
  if not exists(select 1 from public.pick_bottle() where author_name='Sara' and author_country_code='SA') then
    raise exception 'bottle sender metadata missing';
  end if;
end $$;
reset role;
commit;
