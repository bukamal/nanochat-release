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
select public.report_user('00000000-0000-0000-0000-000000000001','spam report for test');

do $$ begin
  if public.is_admin() then raise exception 'normal user is admin'; end if;
  begin
    perform public.admin_reports();
    raise exception 'normal user read reports';
  exception when others then
    if sqlerrm <> 'admin only' then raise; end if;
  end;
end $$;

set local request.jwt.claims='{"app_metadata":{"role":"admin"}}';
do $$ begin
  if not public.is_admin() then raise exception 'admin claim missing'; end if;
  if (select count(*) from public.admin_reports()) <> 1 then raise exception 'report missing'; end if;
  if (select reports_open from public.admin_usage()) <> 1 then raise exception 'usage missing'; end if;
end $$;
select public.admin_resolve_report(
  (select id from public.admin_reports() limit 1),
  'dismissed'
);
do $$ begin
  if (select reports_open from public.admin_usage()) <> 0 then raise exception 'report not resolved'; end if;
end $$;

set local role anon;
do $$ begin
  perform public.admin_reports();
  raise exception 'TEST: anon executed admin_reports';
exception when insufficient_privilege then null;
end $$;
rollback;
