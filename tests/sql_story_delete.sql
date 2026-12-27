\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000001'),
  ('00000000-0000-0000-0000-000000000002');

set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.update_profile('Alice','alice',true);
select public.publish_story('mine');
do $$ begin
  if not public.delete_story((select id from public.story_feed() where author_id='00000000-0000-0000-0000-000000000001' limit 1)) then
    raise exception 'delete_story failed';
  end if;
  if exists(select 1 from public.story_feed() where author_id='00000000-0000-0000-0000-000000000001') then
    raise exception 'story survived delete';
  end if;
end $$;

set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
do $$ begin
  if public.delete_story('00000000-0000-0000-0000-000000000099') then
    raise exception 'stranger deleted story';
  end if;
end $$;
rollback;
