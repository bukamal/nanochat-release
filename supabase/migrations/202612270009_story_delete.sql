-- NanoChat 0.3.16: allow authors to delete their own active stories.
begin;

create or replace function public.delete_story(story_id uuid) returns boolean
language plpgsql security definer set search_path = '' as $$
begin
  delete from public.stories
    where id = story_id and author_id = public.require_user();
  return found;
end $$;

revoke execute on function public.delete_story(uuid) from public, anon, authenticated;
grant execute on function public.delete_story(uuid) to authenticated;

commit;
