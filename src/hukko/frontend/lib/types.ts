export type User = {
  id: number;
  email: string;
  plan: string;
  plan_name: string;
  birth_date: string | null;
  two_factor: boolean;
  used: number;
  limit: number;
  left: number;
};

export type Post = {
  id: string;
  platform: "youtube" | "instagram" | "tiktok";
  status: "queued" | "uploading" | "published" | "failed" | "unknown";
  title: string;
  privacy: string;
  url: string | null;
  error: string | null;
};

export type Job = {
  id: string;
  status: "queued" | "processing" | "done" | "failed";
  stage: string | null;
  edit_style: string;
  style_name: string;
  source_name: string;
  error: string | null;
  created_at: string;
  result: Record<string, unknown> & {
    output_seconds?: number;
    hook?: { title?: string; caption?: string; hashtags?: string[] };
  } | null;
  posts: Post[];
};

export type Style = { id: string; name: string; tagline: string };

export type Accounts = Record<"youtube" | "instagram" | "tiktok", {
  available: boolean;
  connected: boolean;
  name: string | null;
}>;
