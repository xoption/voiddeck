import { callable } from "@decky/api";
import type { Config, ConfigResult, LoadResult, LogResult, ProfilesResult, Result } from "./types";

export const load = callable<[], LoadResult>("load_mapping");
export const apply = callable<[cfg: Config, permanent: boolean], ConfigResult>("apply_mapping");
export const reset = callable<[], ConfigResult>("reset_mapping");
export const getLog = callable<[], LogResult>("get_mapping_log");

export const listProfiles = callable<[], ProfilesResult>("list_profiles");
export const saveProfile = callable<[name: string, cfg: Config], Result>("save_profile");
export const loadProfile = callable<[name: string, cfg: Config], ConfigResult>("load_profile");
export const deleteProfile = callable<[name: string], Result>("delete_profile");

export const communityList = callable<[ctype: number], ProfilesResult>("list_community_profiles");
export const communityGet = callable<[ctype: number, name: string, cfg: Config], ConfigResult>("load_community_profile");
