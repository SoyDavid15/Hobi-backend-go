-- Apply once to the intended Hobi Supabase project.
begin;
create table public.daily_assignments (
    user_id uuid not null references auth.users(id) on delete cascade,
    day date not null,
    challenge jsonb,
    replaced text not null default '',
    lease text not null default '',
    lease_until timestamptz,
    completed boolean not null default false,
    version bigint not null default 1 check (version > 0),
    primary key (user_id, day)
);
alter table public.daily_assignments enable row level security;
revoke all on public.daily_assignments from public, anon, authenticated;
grant select, insert, update, delete on public.daily_assignments to service_role;

-- Account display preferences; auth.users owns identities and passwords.
create table public.profiles (
    user_id uuid primary key references auth.users(id) on delete cascade default auth.uid(),
    name text not null check (char_length(name) between 1 and 30),
    interests text[] not null default '{}' check (cardinality(interests) <= 8 and interests <@ array['Fotografía','Dibujo','Cocina','Deporte','Música','Lectura','Jardinería','Manualidades']::text[]),
    hour time not null default '08:00',
    reminder time not null default '19:00',
    alerts boolean not null default false,
    avatar_path text check (avatar_path is null or split_part(avatar_path, '/', 1) = user_id::text)
);
alter table public.profiles enable row level security;
revoke all on public.profiles from public, anon, authenticated;
grant select, insert, update on public.profiles to authenticated;
grant all on public.profiles to service_role;
create policy profile_read on public.profiles for select to authenticated using ((select auth.uid()) = user_id);
create policy profile_insert on public.profiles for insert to authenticated with check ((select auth.uid()) = user_id);
create policy profile_update on public.profiles for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);

-- Evidence objects are private; completion records must only be written by server code.
create table public.challenge_entries (
    user_id uuid not null,
    day date not null,
    challenge jsonb not null,
    photo_path text not null unique check (split_part(photo_path, '/', 1) = user_id::text),
    completed_at timestamptz not null default now(),
    primary key (user_id, day),
    foreign key (user_id, day) references public.daily_assignments(user_id, day) on delete cascade
);
alter table public.challenge_entries enable row level security;
revoke all on public.challenge_entries from public, anon, authenticated;
grant select on public.challenge_entries to authenticated;
grant all on public.challenge_entries to service_role;
create policy entries_read on public.challenge_entries for select to authenticated using ((select auth.uid()) = user_id);

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('hobi-photos','hobi-photos',false,5242880,array['image/jpeg','image/png','image/webp']);
create policy photos_read on storage.objects for select to authenticated
using (bucket_id = 'hobi-photos' and (storage.foldername(name))[1] = (select auth.uid())::text);
create policy photos_insert on storage.objects for insert to authenticated
with check (bucket_id = 'hobi-photos' and (storage.foldername(name))[1] = (select auth.uid())::text);
-- Only the server can call this RPC. Lock the assignment before verifying completion.
create function public.complete_hobi_challenge(p_user uuid, p_day date, p_challenge text, p_photo text)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $$
declare
    a public.daily_assignments%rowtype;
    e public.challenge_entries%rowtype;
begin
    select * into a from public.daily_assignments
    where user_id = p_user and day = p_day for update;
    if not found or a.challenge is null or a.challenge->>'id' <> p_challenge then
        return jsonb_build_object('error', 'challenge_mismatch');
    end if;
    if a.completed then
        select * into e from public.challenge_entries where user_id = p_user and day = p_day;
        return to_jsonb(e);
    end if;
    if a.lease_until > now() then
        return jsonb_build_object('error', 'in_progress');
    end if;
    if split_part(p_photo, '/', 1) <> p_user::text
        or split_part(p_photo, '/', 2) <> p_day::text
        or split_part(p_photo, '/', 3) <> p_challenge
        or not exists (
        select 1 from storage.objects where bucket_id = 'hobi-photos' and name = p_photo
    ) then
        return jsonb_build_object('error', 'missing_photo');
    end if;
    insert into public.challenge_entries (user_id, day, challenge, photo_path)
    values (p_user, p_day, a.challenge, p_photo) returning * into e;
    update public.daily_assignments set completed = true, version = version + 1,
        lease = '', lease_until = null where user_id = p_user and day = p_day;
    return to_jsonb(e);
end;
$$;
revoke all on function public.complete_hobi_challenge(uuid,date,text,text) from public, anon, authenticated;
grant execute on function public.complete_hobi_challenge(uuid,date,text,text) to service_role;
commit;
