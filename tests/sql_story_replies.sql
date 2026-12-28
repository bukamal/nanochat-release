\set ON_ERROR_STOP on
begin;
insert into auth.users values
  ('00000000-0000-0000-0000-000000000001'),
  ('00000000-0000-0000-0000-000000000002');
set local role authenticated;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.update_profile('Alice','alice',true);
select public.publish_story('my status');
select public.publish_story('my status 2');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
select public.update_profile('Bob','bob',true);
select public.request_contact('00000000-0000-0000-0000-000000000001');
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
select public.respond_contact('00000000-0000-0000-0000-000000000002',true);
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000002';
do $$ begin
  perform public.mark_story_view((select id from public.story_feed() where author_id='00000000-0000-0000-0000-000000000001' limit 1));
  perform public.send_message('10000000-0000-0000-0000-000000000041',
    '00000000-0000-0000-0000-000000000001','reply to story');
  perform public.record_story_reply(
    (select id from public.story_feed() where author_id='00000000-0000-0000-0000-000000000001' limit 1),
    '10000000-0000-0000-0000-000000000041'
  );
end $$;
set local request.jwt.claim.sub='00000000-0000-0000-0000-000000000001';
do $$ begin
  if (select views from public.my_story_stats() limit 1) < 1 then raise exception 'view missing'; end if;
  if (select replies from public.my_story_stats() limit 1) < 1 then raise exception 'reply missing'; end if;
end $$;
reset role;
do $$ begin
  if (select count(*) from public.notification_events where kind='story_reply' and user_id='00000000-0000-0000-0000-000000000001') <> 1 then
    raise exception 'story reply event missing';
  end if;
end $$;
rollback;
