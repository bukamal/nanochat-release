-- NanoChat 0.3.3: admin report queue and usage monitoring.
begin;

alter table public.reports
  add column if not exists status text not null default 'open'
    check (status in ('open','dismissed','actioned'));
alter table public.reports
  add column if not exists resolved_at timestamptz;
alter table public.reports
  add column if not exists resolved_by uuid references public.profiles(id) on delete set null;
create index if not exists reports_status_created on public.reports(status, created_at desc);

create or replace function public.is_admin() returns boolean
language sql stable security definer set search_path = '' as $$
  select coalesce((auth.jwt() -> 'app_metadata' ->> 'role') = 'admin', false);
$$;

create or replace function public.require_admin() returns uuid
language plpgsql stable security definer set search_path = '' as $$
declare
  me uuid := public.require_user();
begin
  if not public.is_admin() then
    raise exception 'admin only';
  end if;
  return me;
end $$;

create or replace function public.admin_reports()
returns table(
  id uuid, reporter_id uuid, reporter_name text, reporter_nano_id bigint,
  subject_id uuid, subject_name text, subject_nano_id bigint,
  reason text, status text, created_at timestamptz, resolved_at timestamptz
)
language plpgsql stable security definer set search_path = '' as $$
begin
  perform public.require_admin();
  return query
    select r.id, r.reporter_id, rp.display_name, rp.nano_id,
           r.subject_id, sp.display_name, sp.nano_id,
           r.reason, r.status, r.created_at, r.resolved_at
    from public.reports r
    join public.profiles rp on rp.id = r.reporter_id
    join public.profiles sp on sp.id = r.subject_id
    order by (r.status = 'open') desc, r.created_at desc
    limit 200;
end $$;

create or replace function public.admin_resolve_report(report_id uuid, new_status text) returns void
language plpgsql security definer set search_path = '' as $$
declare
  me uuid := public.require_admin();
begin
  if new_status not in ('open','dismissed','actioned') then
    raise exception 'invalid report status';
  end if;
  update public.reports
    set status = new_status,
        resolved_at = case when new_status = 'open' then null else now() end,
        resolved_by = case when new_status = 'open' then null else me end
    where id = report_id;
  if not found then
    raise exception 'report not found';
  end if;
end $$;

create or replace function public.admin_usage()
returns table(
  profiles bigint, envelopes_pending bigint, bottles_active bigint,
  stories_active bigint, reports_open bigint
)
language plpgsql stable security definer set search_path = '' as $$
begin
  perform public.require_admin();
  return query select
    (select count(*) from public.profiles),
    (select count(*) from public.envelopes where delivered_at is null and expires_at > now()),
    (select count(*) from public.bottles where expires_at > now()),
    (select count(*) from public.stories where expires_at > now()),
    (select count(*) from public.reports where status = 'open');
end $$;

revoke execute on function public.is_admin(), public.require_admin(),
  public.admin_reports(), public.admin_resolve_report(uuid, text), public.admin_usage()
  from public, anon, authenticated;
grant execute on function public.is_admin(), public.admin_reports(),
  public.admin_resolve_report(uuid, text), public.admin_usage()
  to authenticated;

commit;
