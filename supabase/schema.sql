-- Doodle Zoo schema on Supabase project doodle-zoo (ekskrxajsbqidhrfoakk).
-- Created 2026-11-30. The Vercel serverless API is the only writer, using the
-- service_role key; the anon key is stored in Vercel but never used by the app.
-- Row level security is enabled with no policies, so only the service_role
-- key (which bypasses RLS) and direct SQL can touch these tables.

create table if not exists public.meta (
  id int primary key,
  next_id int not null default 1,
  next_custom_id int not null default 1
);

create table if not exists public.animals (
  id bigint primary key,
  name text not null,
  species text not null,
  species_label text not null,
  habitat text not null,
  image_url text not null,
  frames jsonb,
  artist_name text not null default '访客',
  device_id text,
  score int not null default 0,
  verdict text not null default '',
  comment text not null default '',
  suggestion text not null default '',
  special_approval boolean not null default false,
  created_at timestamptz not null,
  last_fed_at timestamptz not null,
  satiety_updated_at timestamptz,
  satiety int,
  affection int not null default 0,
  level int not null default 1,
  feed_count int not null default 0,
  play_count int not null default 0,
  rating_avg double precision,
  rating_count int not null default 0,
  ratings jsonb not null default '{}'::jsonb,
  is_custom boolean not null default false,
  custom_kind text,
  custom_description text,
  custom_foods text[],
  custom_species_id text
);

create table if not exists public.custom_species (
  id text primary key,
  label text not null,
  description text not null default '',
  kind text not null,
  habitat text not null,
  foods text[] not null default '{}',
  friendly_with text[] not null default '{}',
  created_by text not null default '',
  created_at timestamptz not null
);

create table if not exists public.keeper_board (
  nickname text not null,
  points int not null default 0,
  week text not null,
  primary key (nickname, week)
);

create table if not exists public.devices (
  device_id text primary key,
  inventory jsonb not null default '{"apple": 3, "grass": 2, "seed": 1}'::jsonb,
  feed_count int not null default 0,
  rate_count int not null default 0,
  five_star_count int not null default 0,
  pick_count int not null default 0,
  play_count int not null default 0,
  soothe_count int not null default 0,
  keeper_points int not null default 0,
  achievements text[] not null default '{}',
  tasks_date text not null default '',
  tasks jsonb not null default '{"feed": 0, "rate": 0, "play": 0}'::jsonb,
  tasks_claimed text[] not null default '{}'
);

create table if not exists public.trees (
  id text primary key,
  apples int not null default 5,
  updated_at bigint not null
);

create table if not exists public.sources (
  id text primary key,
  stock int not null default 5,
  updated_at bigint not null
);

alter table public.meta enable row level security;
alter table public.animals enable row level security;
alter table public.custom_species enable row level security;
alter table public.keeper_board enable row level security;
alter table public.devices enable row level security;
alter table public.trees enable row level security;
alter table public.sources enable row level security;
