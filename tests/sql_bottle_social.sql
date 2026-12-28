\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000006'),
  ('00000000-0000-0000-0000-000000000007');
set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000006';
select public.set_country('SA','السعودية');
select public.throw_bottle('عبوة للاختبار');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000007';
select public.set_country('EG','مصر');
do $$ declare b_id uuid; begin
  select id into b_id from public.pick_bottle();
  if b_id is null then raise exception 'bottle not picked'; end if;
  perform public.reply_bottle(b_id, 'رد من مصر');
  if not exists(select 1 from public.bottle_replies(b_id) where body='رد من مصر' and author_country_code='EG') then
    raise exception 'bottle reply missing';
  end if;
  if not public.release_bottle(b_id) then raise exception 'release failed'; end if;
  if (select status from public.bottles where id=b_id) <> 'returned' then raise exception 'status not returned'; end if;
  perform public.report_bottle(b_id, 'محتوى مسيء');
end $$;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000006';
do $$ begin
  if not exists(select 1 from public.my_bottles() where status='returned') then raise exception 'my bottles status missing'; end if;
  if not exists(select 1 from public.trip_history()) then
    -- no trips is fine; function must at least execute
    null;
  end if;
end $$;
reset role;
commit;
