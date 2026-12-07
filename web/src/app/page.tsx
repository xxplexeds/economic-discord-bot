"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";

const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

type Auth = {
  user: { id: string; username: string; global_name: string | null; avatar_url: string | null };
  is_admin: boolean;
  can_manage_balance_command_roles: boolean;
  can_manage_shop: boolean;
  csrf_token: string;
};

type Dashboard = {
  user: { id: string; name: string; username: string; avatar_url: string | null };
  wallet: string;
  rank: number;
  account_created_at: string;
  transaction_count: number;
};

type Transaction = {
  id: string;
  type: string;
  amount: string;
  fee: string;
  note: string | null;
  sender_id: string | null;
  recipient_id: string | null;
  created_at: string;
};

type TransactionPage = { items: Transaction[]; total: number; limit: number; offset: number };
type AdminOverview = {
  members: number;
  wallet_total: string;
  shared_bank_total: string;
  circulation: string;
  transactions_24h: number;
  volume_24h: string;
  recent_transactions: Array<{ id: string; type: string; amount: string; created_at: string; actor_id: string | null }>;
};
type AdminMember = {
  id: string;
  name: string;
  username: string;
  avatar_url: string | null;
  wallet: string;
  has_profile: boolean;
  bank_id: string | null;
  bank_name: string | null;
};
type AdminShopPurchase = {
  receipt_id: string;
  item_name: string;
  item_emoji: string;
  price_paid: string;
  discord_role_id: string | null;
  role_fulfillment_status: string;
  role_revocation_status: string;
  created_at: string | null;
  is_removed: boolean;
  removed_at: string | null;
  removed_by: string | null;
  removal_refunded: boolean;
  removal_reason: string | null;
};
type BankProfile = {
  id: string;
  name: string;
  description: string | null;
  banner_url: string | null;
  logo_url: string | null;
  is_owner: boolean;
  owner_id: string;
  balance: string;
};
type BankSummary = { id: string; name: string; owner_id: string; member_count: number };
type BankSystemControls = {
  bank_enabled: boolean;
  maintenance_enabled: boolean;
  allow_creation: boolean;
  allow_transfers: boolean;
  allow_invitations: boolean;
  maintenance_message: string;
};
type BadgeDefinition = { type: string; label: string; emoji: string };
type BadgeAssignment = {
  id: string;
  target_type: "user" | "role";
  target_id: string;
  target_name: string;
  badge_type: string;
  badge_label: string;
  badge_emoji: string;
  assigned_by: string;
  created_at: string | null;
};
type BadgeAdminData = {
  types: BadgeDefinition[];
  roles: Array<{ id: string; name: string }>;
  assignments: BadgeAssignment[];
  assets: Record<string, { file_name: string; updated_at: string | null }>;
};
type MemberBadgeState = {
  assigned_badges: BadgeDefinition[];
  visible_badges: BadgeDefinition[];
  hidden_badge_types: string[];
};
type BalanceCommandRole = { id: string; name: string; position: number; assigned: boolean };
type EconomyTestAccess = { enabled: boolean; roles: BalanceCommandRole[] };
type EconomyLogging = {
  channel_id: string | null;
  delivery_method: "bot" | "webhook";
  channels: Array<{ id: string; name: string }>;
};
type ChallengeSettings = {
  channel_id: string | null;
  channels: Array<{ id: string; name: string }>;
};
type ChallengeSummary = {
  id: string;
  title: string;
  location: string;
  description: string | null;
  banner_url: string | null;
  created_by: string;
  created_at: string | null;
  discord_channel_id: string | null;
  discord_message_id: string | null;
  published_at: string | null;
  completed_at: string | null;
  publish_error: string | null;
};
type ShopRole = { id: string; name: string; position: number };
type ShopItem = {
  id: string;
  name: string;
  emoji: string;
  description: string;
  price: string;
  stock: number | null;
  role_id: string | null;
  role_name: string | null;
  image_url: string | null;
  is_active: boolean;
};
type ShopManagementData = { items: ShopItem[]; roles: ShopRole[] };

class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function apiRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...init,
      credentials: "include",
      headers: {
        ...(init.body && !(init.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
        ...init.headers,
      },
    });
  } catch {
    throw new Error("Cannot connect to the Fihcoin API. Check NEXT_PUBLIC_API_URL and the API service.");
  }
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") message = body.detail;
    } catch {
      // Use the HTTP status when the server does not return JSON.
    }
    throw new ApiError(message, response.status);
  }
  return response.json() as Promise<T>;
}

function money(value: string) {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value);
  if (!match) return `${value} FC`;
  const [, sign, integer, fraction = ""] = match;
  const grouped = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${grouped}.${fraction.padEnd(2, "0").slice(0, 2)} FC`;
}

function date(value: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

function imageUrl(value: string) {
  return value.startsWith("http://") || value.startsWith("https://") ? value : `${API_URL}${value}`;
}

export default function Home() {
  const [auth, setAuth] = useState<Auth | null>(null);
  const [dashboard, setDashboard] = useState<Dashboard | null>(null);
  const [transactions, setTransactions] = useState<TransactionPage | null>(null);
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [members, setMembers] = useState<AdminMember[]>([]);
  const [banks, setBanks] = useState<BankSummary[]>([]);
  const [bankControls, setBankControls] = useState<BankSystemControls | null>(null);
  const [bankControlsError, setBankControlsError] = useState("");
  const [badgeAdminData, setBadgeAdminData] = useState<BadgeAdminData | null>(null);
  const [badgeAdminError, setBadgeAdminError] = useState("");
  const [badgeTargetType, setBadgeTargetType] = useState<"user" | "role">("user");
  const [badgeTargetId, setBadgeTargetId] = useState("");
  const [selectedBadgeTypes, setSelectedBadgeTypes] = useState<string[]>(["verified"]);
  const [badgeAssetArchive, setBadgeAssetArchive] = useState<File | null>(null);
  const [bankVerificationUserId, setBankVerificationUserId] = useState("");
  const [bankVerificationTypes, setBankVerificationTypes] = useState<string[]>(["bank-verified"]);
  const [memberBadgeState, setMemberBadgeState] = useState<MemberBadgeState | null>(null);
  const [hiddenBadgeTypes, setHiddenBadgeTypes] = useState<string[]>([]);
  const [memberBadgeError, setMemberBadgeError] = useState("");
  const [commandRoles, setCommandRoles] = useState<BalanceCommandRole[]>([]);
  const [roleToAssign, setRoleToAssign] = useState("");
  const [commandRolesError, setCommandRolesError] = useState("");
  const [economyTestAccess, setEconomyTestAccess] = useState<EconomyTestAccess | null>(null);
  const [testerRoleToAssign, setTesterRoleToAssign] = useState("");
  const [economyTestAccessError, setEconomyTestAccessError] = useState("");
  const [economyLogging, setEconomyLogging] = useState<EconomyLogging | null>(null);
  const [economyLoggingError, setEconomyLoggingError] = useState("");
  const [challengeSettings, setChallengeSettings] = useState<ChallengeSettings | null>(null);
  const [challengeSettingsError, setChallengeSettingsError] = useState("");
  const [challenges, setChallenges] = useState<ChallengeSummary[]>([]);
  const [challengeTitle, setChallengeTitle] = useState("");
  const [challengeLocation, setChallengeLocation] = useState("");
  const [challengeDescription, setChallengeDescription] = useState("");
  const [challengeBanner, setChallengeBanner] = useState<File | null>(null);
  const [challengeBannerPreview, setChallengeBannerPreview] = useState<string | null>(null);
  const [shopItems, setShopItems] = useState<ShopItem[]>([]);
  const [shopRoles, setShopRoles] = useState<ShopRole[]>([]);
  const [editingShopItem, setEditingShopItem] = useState<ShopItem | null>(null);
  const [shopName, setShopName] = useState("");
  const [shopEmoji, setShopEmoji] = useState("🎁");
  const [shopDescription, setShopDescription] = useState("");
  const [shopPrice, setShopPrice] = useState("");
  const [shopStock, setShopStock] = useState("");
  const [shopRoleId, setShopRoleId] = useState("");
  const [shopImage, setShopImage] = useState<File | null>(null);
  const [shopImagePreview, setShopImagePreview] = useState<string | null>(null);
  const [removeShopImage, setRemoveShopImage] = useState(false);
  const [bankProfile, setBankProfile] = useState<BankProfile | null>(null);
  const [bankName, setBankName] = useState("");
  const [bankDescription, setBankDescription] = useState("");
  const [bankBanner, setBankBanner] = useState<File | null>(null);
  const [bankLogo, setBankLogo] = useState<File | null>(null);
  const [disbandConfirmation, setDisbandConfirmation] = useState("");
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<AdminMember | null>(null);
  const [memberShopPurchases, setMemberShopPurchases] = useState<AdminShopPurchase[]>([]);
  const [memberShopPurchasesLoading, setMemberShopPurchasesLoading] = useState(false);
  const [memberShopPurchasesError, setMemberShopPurchasesError] = useState("");
  const [removingPurchaseId, setRemovingPurchaseId] = useState<string | null>(null);
  const [selectedBankId, setSelectedBankId] = useState("");
  const [balance, setBalance] = useState("");
  const [reason, setReason] = useState("");
  const [pageOffset, setPageOffset] = useState(0);
  const [busy, setBusy] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loginMessage, setLoginMessage] = useState("");

  useEffect(() => {
    if (!shopImage) {
      setShopImagePreview(null);
      return;
    }
    const previewUrl = URL.createObjectURL(shopImage);
    setShopImagePreview(previewUrl);
    return () => URL.revokeObjectURL(previewUrl);
  }, [shopImage]);

  useEffect(() => {
    if (!challengeBanner) {
      setChallengeBannerPreview(null);
      return;
    }
    const previewUrl = URL.createObjectURL(challengeBanner);
    setChallengeBannerPreview(previewUrl);
    return () => URL.revokeObjectURL(previewUrl);
  }, [challengeBanner]);

  const loadShopData = useCallback(async () => {
    const data = await apiRequest<ShopManagementData>("/api/admin/shop");
    setShopItems(data.items);
    setShopRoles(data.roles);
  }, []);


  const reloadBankControls = useCallback(async () => {
    setBankControlsError("");
    try {
      const settings = await apiRequest<BankSystemControls>("/api/admin/bank/settings");
      setBankControls(settings);
    } catch (requestError) {
      setBankControls(null);
      setBankControlsError(errorText(requestError));
    }
  }, []);


  const reloadAdminBadges = useCallback(async () => {
    setBadgeAdminError("");
    try {
      const data = await apiRequest<BadgeAdminData>("/api/admin/badges");
      setBadgeAdminData(data);
      setSelectedBadgeTypes((current) => current.filter((badgeType) =>
        data.types.some((badge) => badge.type === badgeType)
      ));
    } catch (requestError) {
      setBadgeAdminData(null);
      setBadgeAdminError(errorText(requestError));
    }
  }, []);

  const reloadMemberBadges = useCallback(async () => {
    setMemberBadgeError("");
    try {
      const state = await apiRequest<MemberBadgeState>("/api/me/badges");
      setMemberBadgeState(state);
      setHiddenBadgeTypes(state.hidden_badge_types);
    } catch (requestError) {
      setMemberBadgeState(null);
      setHiddenBadgeTypes([]);
      setMemberBadgeError(errorText(requestError));
    }
  }, []);

  const reloadCommandRoles = useCallback(async () => {
    setCommandRolesError("");
    try {
      const access = await apiRequest<{ roles: BalanceCommandRole[] }>(
        "/api/admin/balance-command-roles",
      );
      setCommandRoles(access.roles);
      setRoleToAssign(access.roles.find((role) => !role.assigned)?.id || "");
      return true;
    } catch (requestError) {
      setCommandRoles([]);
      setRoleToAssign("");
      setCommandRolesError(errorText(requestError));
      return false;
    }
  }, []);

  const reloadEconomyTestAccess = useCallback(async () => {
    setEconomyTestAccessError("");
    try {
      const access = await apiRequest<EconomyTestAccess>("/api/admin/economy-test-access");
      setEconomyTestAccess(access);
      setTesterRoleToAssign(access.roles.find((role) => !role.assigned)?.id || "");
      return true;
    } catch (requestError) {
      setEconomyTestAccess(null);
      setTesterRoleToAssign("");
      setEconomyTestAccessError(errorText(requestError));
      return false;
    }
  }, []);

  const reloadEconomyLogging = useCallback(async () => {
    setEconomyLoggingError("");
    try {
      const settings = await apiRequest<EconomyLogging>("/api/admin/economy-logging");
      setEconomyLogging(settings);
      return true;
    } catch (requestError) {
      setEconomyLogging(null);
      setEconomyLoggingError(errorText(requestError));
      return false;
    }
  }, []);

  const reloadChallengeData = useCallback(async () => {
    setChallengeSettingsError("");
    try {
      const [settings, challengeList] = await Promise.all([
        apiRequest<ChallengeSettings>("/api/admin/challenges/settings"),
        apiRequest<{ items: ChallengeSummary[] }>("/api/admin/challenges"),
      ]);
      setChallengeSettings(settings);
      setChallenges(challengeList.items);
      return true;
    } catch (requestError) {
      setChallengeSettings(null);
      setChallenges([]);
      setChallengeSettingsError(errorText(requestError));
      return false;
    }
  }, []);

  const loadPage = useCallback(async (offset = 0) => {
    setBusy(true);
    setError("");
    try {
      const signedIn = await apiRequest<Auth>("/auth/me");
      setAuth(signedIn);
      const [profile, history, memberBank] = await Promise.all([
        apiRequest<Dashboard>("/api/me"),
        apiRequest<TransactionPage>(`/api/me/transactions?limit=8&offset=${offset}`),
        apiRequest<{ bank: BankProfile | null }>("/api/me/bank"),
      ]);
      setDashboard(profile);
      setTransactions(history);
      setPageOffset(offset);
      setBankProfile(memberBank.bank);
      setBankName(memberBank.bank?.name || "");
      setBankDescription(memberBank.bank?.description || "");
      await reloadMemberBadges();
      if (signedIn.can_manage_balance_command_roles) {
        await Promise.all([
          reloadCommandRoles(),
          reloadEconomyTestAccess(),
          reloadEconomyLogging(),
          reloadChallengeData(),
        ]);
      } else {
        setCommandRoles([]);
        setRoleToAssign("");
        setCommandRolesError("");
        setEconomyTestAccess(null);
        setTesterRoleToAssign("");
        setEconomyTestAccessError("");
        setEconomyLogging(null);
        setEconomyLoggingError("");
        setChallengeSettings(null);
        setChallengeSettingsError("");
        setChallenges([]);
      }
      if (signedIn.can_manage_shop) {
        await loadShopData();
      } else {
        setShopItems([]);
        setShopRoles([]);
      }
      if (signedIn.is_admin) {
        // Load these independently before unrelated overview requests. A failure in
        // analytics or bank listing must not leave the management forms unrendered.
        await Promise.all([reloadBankControls(), reloadAdminBadges()]);
        const [adminOverview, bankList] = await Promise.all([
          apiRequest<AdminOverview>("/api/admin/overview"),
          apiRequest<{ items: BankSummary[] }>("/api/admin/banks"),
        ]);
        setOverview(adminOverview);
        setBanks(bankList.items);
      } else {
        setOverview(null);
        setBanks([]);
        setBankControls(null);
        setBankControlsError("");
        setBadgeAdminData(null);
        setBadgeAdminError("");
      }
    } catch (requestError) {
      const sessionExpired = requestError instanceof ApiError && requestError.status === 401;
      setError(sessionExpired ? "" : errorText(requestError));
      if (sessionExpired) {
        setAuth(null);
        setDashboard(null);
        setTransactions(null);
        setBankProfile(null);
      }
    } finally {
      setBusy(false);
    }
  }, [loadShopData, reloadAdminBadges, reloadBankControls, reloadChallengeData, reloadCommandRoles, reloadEconomyLogging, reloadEconomyTestAccess, reloadMemberBadges]);

  useEffect(() => {
    void loadPage();
  }, [loadPage]);

  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("login_error") === "not_member") {
      setLoginMessage("This Discord account is not a member of the configured server.");
    }
  }, []);

  async function assignBadges(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !badgeTargetId.trim() || selectedBadgeTypes.length === 0) return;
    if (!/^\d{5,20}$/.test(badgeTargetId.trim())) {
      setError("Enter a valid Discord ID.");
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const data = await apiRequest<BadgeAdminData>("/api/admin/badges", {
        method: "POST",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({
          target_type: badgeTargetType,
          target_id: badgeTargetId.trim(),
          badge_types: selectedBadgeTypes,
        }),
      });
      setBadgeAdminData(data);
      setBadgeTargetId("");
      setNotice("Badge assignments saved.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }


  async function verifyBankMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !bankVerificationUserId.trim() || bankVerificationTypes.length === 0) return;
    if (!/^[0-9]{5,20}$/.test(bankVerificationUserId.trim())) {
      setError("Enter a valid Discord ID.");
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const data = await apiRequest<BadgeAdminData>("/api/admin/badges", {
        method: "POST",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({
          target_type: "user",
          target_id: bankVerificationUserId.trim(),
          badge_types: bankVerificationTypes,
        }),
      });
      setBadgeAdminData(data);
      setBankVerificationUserId("");
      setNotice("Bank verification badges assigned.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function uploadBadgeAssets(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !badgeAssetArchive) return;
    if (badgeAssetArchive.size > 2_000_000) {
      setError("The badge ZIP must be 2 MB or smaller.");
      return;
    }
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const dataUrl = await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => {
          if (typeof reader.result === "string") resolve(reader.result);
          else reject(new Error("Could not read the badge ZIP."));
        };
        reader.onerror = () => reject(new Error("Could not read the badge ZIP."));
        reader.readAsDataURL(badgeAssetArchive);
      });
      const archiveBase64 = dataUrl.split(",", 2)[1];
      if (!archiveBase64) throw new Error("The selected file could not be encoded.");
      const data = await apiRequest<BadgeAdminData>("/api/admin/badges/assets", {
        method: "PUT",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({ archive_base64: archiveBase64 }),
      });
      setBadgeAdminData(data);
      setBadgeAssetArchive(null);
      setNotice("Badge artwork imported. The bot will register the icons as server emojis when members next use /balance or /profile.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function revokeBadge(assignment: BadgeAssignment) {
    if (!auth) return;
    if (!window.confirm("Revoke " + assignment.badge_label + " from " + assignment.target_name + "?")) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const data = await apiRequest<BadgeAdminData>("/api/admin/badges/" + assignment.id, {
        method: "DELETE",
        headers: { "X-CSRF-Token": auth.csrf_token },
      });
      setBadgeAdminData(data);
      setNotice(assignment.badge_label + " was revoked.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function saveMemberBadgePreferences(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const state = await apiRequest<MemberBadgeState>("/api/me/badges", {
        method: "PUT",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({ hidden_badge_types: hiddenBadgeTypes }),
      });
      setMemberBadgeState(state);
      setHiddenBadgeTypes(state.hidden_badge_types);
      setNotice("Your badge display preferences were saved.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function searchMembers(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      const result = await apiRequest<{ items: AdminMember[] }>(
        `/api/admin/members?query=${encodeURIComponent(search.trim())}`,
      );
      setMembers(result.items);
      setSelected(null);
      setMemberShopPurchases([]);
      setMemberShopPurchasesError("");
    } catch (requestError) {
      setError(errorText(requestError));
    }
  }

  async function loadMemberShopPurchases(memberId: string) {
    setMemberShopPurchasesLoading(true);
    setMemberShopPurchasesError("");
    try {
      const result = await apiRequest<{ items: AdminShopPurchase[] }>(
        `/api/admin/members/${memberId}/shop-inventory`,
      );
      setMemberShopPurchases(result.items);
    } catch (requestError) {
      setMemberShopPurchases([]);
      setMemberShopPurchasesError(errorText(requestError));
    } finally {
      setMemberShopPurchasesLoading(false);
    }
  }

  function selectAdminMember(member: AdminMember) {
    setSelected(member);
    setBalance(member.wallet);
    setSelectedBankId(member.bank_id || "");
    setMemberShopPurchases([]);
    setMemberShopPurchasesError("");
    void loadMemberShopPurchases(member.id);
  }

  async function removeMemberShopPurchase(
    purchase: AdminShopPurchase,
    refund: boolean,
  ) {
    if (!selected || !auth) return;
    const refundText = refund ? `refund ${money(purchase.price_paid)} to their wallet` : "remove it without a refund";
    if (!window.confirm(`Remove ${purchase.item_name} from ${selected.name}'s inventory and ${refundText}? Finite stock will be restored and the item's Discord role will be revoked.`)) return;
    const reason = window.prompt("Enter a reason for this audited removal:");
    if (!reason?.trim()) return;

    setRemovingPurchaseId(purchase.receipt_id);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest<{
        refunded: boolean;
        refund_amount: string;
        role_revocation_status: string;
      }>(
        `/api/admin/members/${selected.id}/shop-inventory/${purchase.receipt_id}/remove`,
        {
          method: "POST",
          headers: { "X-CSRF-Token": auth.csrf_token },
          body: JSON.stringify({ refund, reason: reason.trim() }),
        },
      );
      setNotice(
        `Removed ${purchase.item_name} from ${selected.name}'s inventory` +
        (result.refunded ? ` and refunded ${money(result.refund_amount)}.` : " without a refund.") +
        (result.role_revocation_status === "failed"
          ? " Discord could not remove the reward role; use Retry role removal below."
          : ""),
      );
      await loadMemberShopPurchases(selected.id);
      const refreshed = await apiRequest<{ items: AdminMember[] }>(
        `/api/admin/members?query=${encodeURIComponent(search.trim())}`,
      );
      setMembers(refreshed.items);
      setSelected(refreshed.items.find((member) => member.id === selected.id) || selected);
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setRemovingPurchaseId(null);
    }
  }

  async function retryShopRoleRevocation(purchase: AdminShopPurchase) {
    if (!selected || !auth) return;
    setRemovingPurchaseId(purchase.receipt_id);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest<{ role_revocation_status: string }>(
        `/api/admin/members/${selected.id}/shop-inventory/${purchase.receipt_id}/retry-role-revocation`,
        {
          method: "POST",
          headers: { "X-CSRF-Token": auth.csrf_token },
        },
      );
      setNotice(result.role_revocation_status === "failed"
        ? "Discord still could not remove the role. Check the bot's Manage Roles permission and hierarchy."
        : "Shop reward role cleanup is complete.");
      await loadMemberShopPurchases(selected.id);
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setRemovingPurchaseId(null);
    }
  }

  async function setExactBalance(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || !auth) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      if (!window.confirm(`Set ${selected.name}'s wallet balance to ${money(balance)}? This replaces the current balance and is recorded in the audit log.`)) {
        return;
      }
      const result = await apiRequest<{ balance: string; account_type: string }>(
        `/api/admin/members/${selected.id}/balance`,
        {
          method: "POST",
          headers: { "X-CSRF-Token": auth.csrf_token },
          body: JSON.stringify({ account_type: "wallet", balance, reason }),
        },
      );
      setNotice(`${selected.name}'s wallet balance is now ${money(result.balance)}.`);
      setBalance("");
      setReason("");
      const refreshed = await apiRequest<{ items: AdminMember[] }>(
        `/api/admin/members?query=${encodeURIComponent(search.trim())}`,
      );
      setMembers(refreshed.items);
      setSelected(refreshed.items.find((member) => member.id === selected.id) || null);
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function saveBankProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth) return;
    setSaving(true);
    setError("");
    setNotice("");
    const formData = new FormData();
    formData.set("name", bankName);
    formData.set("description", bankDescription);
    if (bankBanner) formData.set("banner", bankBanner);
    if (bankLogo) formData.set("logo", bankLogo);
    try {
      const result = await apiRequest<{ bank: BankProfile }>("/api/me/bank", {
        method: bankProfile ? "PUT" : "POST",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: formData,
      });
      setBankProfile(result.bank);
      setBankName(result.bank.name);
      setBankDescription(result.bank.description || "");
      setBankBanner(null);
      setBankLogo(null);
      setNotice(bankProfile ? "Bank profile updated." : "Your bank was created.");
      if (auth.is_admin) {
        const bankList = await apiRequest<{ items: BankSummary[] }>("/api/admin/banks");
        setBanks(bankList.items);
      }
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function saveBankControls(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !bankControls) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const saved = await apiRequest<BankSystemControls>("/api/admin/bank/settings", {
        method: "PUT",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify(bankControls),
      });
      setBankControls(saved);
      setBankControlsError("");
      setNotice("Bank controls saved. Operational changes apply to new bank actions immediately.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function disbandOwnBank(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !bankProfile) return;
    if (!window.confirm(`Disband ${bankProfile.name}? Its shared vault must be empty. This cannot be undone.`)) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest<{ name: string }>("/api/me/bank", {
        method: "DELETE",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({ confirmation_name: disbandConfirmation }),
      });
      setNotice(`${result.name} was disbanded.`);
      setBankProfile(null);
      setBankName("");
      setBankDescription("");
      setDisbandConfirmation("");
      if (auth.is_admin) {
        const bankList = await apiRequest<{ items: BankSummary[] }>("/api/admin/banks");
        setBanks(bankList.items);
      }
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function reassignBank(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !selected || !selectedBankId) return;
    const selectedBank = banks.find((bank) => bank.id === selectedBankId);
    if (!selectedBank) return;
    if (!window.confirm(`Move ${selected.name} to ${selectedBank.name}? Their wallet balance and bank vault balances will not change.`)) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const result = await apiRequest<{ bank_name: string; notified: boolean; changed: boolean }>(
        `/api/admin/members/${selected.id}/bank`,
        {
          method: "POST",
          headers: { "X-CSRF-Token": auth.csrf_token },
          body: JSON.stringify({ bank_id: selectedBankId }),
        },
      );
      setNotice(!result.changed
        ? `${selected.name} is already a member of ${result.bank_name}.`
        : `${selected.name} was moved to ${result.bank_name}.${result.notified ? " They were notified by DM." : " Discord could not deliver a DM notification."}`);
      const refreshed = await apiRequest<{ items: AdminMember[] }>(
        `/api/admin/members?query=${encodeURIComponent(search.trim())}`,
      );
      setMembers(refreshed.items);
      setSelected(refreshed.items.find((member) => member.id === selected.id) || null);
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function assignCommandRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !roleToAssign) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await apiRequest("/api/admin/balance-command-roles", {
        method: "POST",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({ role_id: roleToAssign }),
      });
      const refreshed = await reloadCommandRoles();
      setNotice(refreshed
        ? "Role access updated. Members with this role can now use /add and /subtract."
        : "Role access was saved, but the role list could not be refreshed.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function revokeCommandRole(role: BalanceCommandRole) {
    if (!auth) return;
    if (!window.confirm(`Remove /add and /subtract access from the ${role.name} role?`)) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(`/api/admin/balance-command-roles/${role.id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": auth.csrf_token },
      });
      const refreshed = await reloadCommandRoles();
      setNotice(refreshed
        ? `Removed /add and /subtract access from ${role.name}.`
        : "Role access was removed, but the role list could not be refreshed.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function setEconomyTestAccessEnabled(enabled: boolean) {
    if (!auth || !economyTestAccess) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await apiRequest("/api/admin/economy-test-access", {
        method: "PUT",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({ enabled }),
      });
      const refreshed = await reloadEconomyTestAccess();
      setNotice(refreshed
        ? enabled
          ? "Tester-only access is enabled for member economy commands."
          : "Member economy commands are available to everyone."
        : "The access setting was saved, but its status could not be refreshed.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function saveEconomyLogging(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !economyLogging) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const saved = await apiRequest<{ enabled: boolean; delivery_method: "bot" | "webhook" }>(
        "/api/admin/economy-logging",
        {
          method: "PUT",
          headers: { "X-CSRF-Token": auth.csrf_token },
          body: JSON.stringify({
            channel_id: economyLogging.channel_id || null,
            delivery_method: economyLogging.delivery_method,
          }),
        },
      );
      const refreshed = await reloadEconomyLogging();
      setNotice(refreshed
        ? saved.enabled
          ? `Economy logging is enabled using ${saved.delivery_method === "webhook" ? "a webhook" : "the bot"} in the selected channel.`
          : "Economy logging is disabled."
        : "Logging settings were saved, but could not be refreshed.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function saveChallengeChannel(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !challengeSettings) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await apiRequest("/api/admin/challenges/settings", {
        method: "PUT",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({ channel_id: challengeSettings.channel_id || null }),
      });
      const refreshed = await reloadChallengeData();
      setNotice(refreshed
        ? challengeSettings.channel_id
          ? "Challenge channel saved."
          : "Challenge publishing is disabled."
        : "Challenge channel was saved, but settings could not be refreshed.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function createChallenge(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !challengeSettings?.channel_id) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const formData = new FormData();
      formData.append("title", challengeTitle.trim());
      formData.append("location", challengeLocation.trim());
      formData.append("description", challengeDescription.trim());
      if (challengeBanner) formData.append("banner", challengeBanner);
      await apiRequest<ChallengeSummary>("/api/admin/challenges", {
        method: "POST",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: formData,
      });
      setChallengeTitle("");
      setChallengeLocation("");
      setChallengeDescription("");
      setChallengeBanner(null);
      const refreshed = await reloadChallengeData();
      setNotice(refreshed
        ? "Challenge queued for publication."
        : "Challenge was created, but the challenge list could not be refreshed.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function assignTesterRole(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth || !testerRoleToAssign) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await apiRequest("/api/admin/economy-test-access/roles", {
        method: "POST",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({ role_id: testerRoleToAssign }),
      });
      const refreshed = await reloadEconomyTestAccess();
      setNotice(refreshed
        ? "Tester role access updated."
        : "Tester role access was saved, but the list could not be refreshed.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function revokeTesterRole(role: BalanceCommandRole) {
    if (!auth) return;
    if (!window.confirm(`Remove beta tester access from the ${role.name} role?`)) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(`/api/admin/economy-test-access/roles/${role.id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": auth.csrf_token },
      });
      const refreshed = await reloadEconomyTestAccess();
      setNotice(refreshed
        ? `Removed beta tester access from ${role.name}.`
        : "Tester role access was removed, but the list could not be refreshed.");
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  function resetShopForm() {
    setEditingShopItem(null);
    setShopName("");
    setShopEmoji("🎁");
    setShopDescription("");
    setShopPrice("");
    setShopStock("");
    setShopRoleId("");
    setShopImage(null);
    setRemoveShopImage(false);
  }

  function editShopItem(item: ShopItem) {
    setEditingShopItem(item);
    setShopName(item.name);
    setShopEmoji(item.emoji);
    setShopDescription(item.description);
    setShopPrice(item.price);
    setShopStock(item.stock === null ? "" : String(item.stock));
    setShopRoleId(item.role_id || "");
    setShopImage(null);
    setRemoveShopImage(false);
    setError("");
    setNotice("");
  }

  async function saveShopItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!auth) return;
    const stockValue = shopStock.trim() ? Number(shopStock) : null;
    if (stockValue !== null && (!Number.isInteger(stockValue) || stockValue < 0 || stockValue > 2147483647)) {
      setError("Stock must be a whole number from 0 to 2,147,483,647, or blank for unlimited.");
      return;
    }

    setSaving(true);
    setError("");
    setNotice("");
    try {
      const payload = {
        name: shopName.trim(),
        emoji: shopEmoji.trim(),
        description: shopDescription.trim(),
        price: shopPrice,
        stock: stockValue,
        role_id: shopRoleId || null,
      };
      const savedItem = await apiRequest<{ id: string }>(
        editingShopItem
          ? `/api/admin/shop/items/${editingShopItem.id}`
          : "/api/admin/shop/items",
        {
          method: editingShopItem ? "PUT" : "POST",
          headers: { "X-CSRF-Token": auth.csrf_token },
          body: JSON.stringify(payload),
        },
      );
      try {
        if (shopImage) {
          const formData = new FormData();
          formData.append("image", shopImage);
          await apiRequest(
            `/api/admin/shop/items/${savedItem.id}/image`,
            {
              method: "POST",
              headers: { "X-CSRF-Token": auth.csrf_token },
              body: formData,
            },
          );
        } else if (removeShopImage && editingShopItem?.image_url) {
          await apiRequest(
            `/api/admin/shop/items/${savedItem.id}/image`,
            {
              method: "DELETE",
              headers: { "X-CSRF-Token": auth.csrf_token },
            },
          );
        }
      } catch (imageError) {
        await loadShopData();
        if (!editingShopItem) {
          setEditingShopItem({
            id: savedItem.id,
            ...payload,
            role_name: null,
            image_url: null,
            is_active: true,
          });
        }
        setError(`Item details were saved, but its image could not be updated: ${errorText(imageError)}`);
        return;
      }
      await loadShopData();
      setNotice(
        editingShopItem
          ? "Shop item updated."
          : "Shop item created.",
      );
      resetShopForm();
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function setShopItemActive(item: ShopItem, isActive: boolean) {
    if (!auth) return;
    if (!isActive && !window.confirm(`Remove ${item.name} from the shop? Existing purchases will be kept.`)) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await apiRequest(`/api/admin/shop/items/${item.id}/status`, {
        method: "PATCH",
        headers: { "X-CSRF-Token": auth.csrf_token },
        body: JSON.stringify({ is_active: isActive }),
      });
      await loadShopData();
      setNotice(isActive ? `${item.name} is active in the shop.` : `${item.name} was removed from the shop.`);
      if (editingShopItem?.id === item.id && !isActive) resetShopForm();
    } catch (requestError) {
      setError(errorText(requestError));
    } finally {
      setSaving(false);
    }
  }

  async function signOut() {
    if (!auth) return;
    setError("");
    try {
      await apiRequest("/auth/logout", {
        method: "POST",
        headers: { "X-CSRF-Token": auth.csrf_token },
      });
      setAuth(null);
      setDashboard(null);
      setTransactions(null);
      setOverview(null);
      setBankProfile(null);
      setBanks([]);
      setBankControls(null);
      setBankControlsError("");
      setBadgeAdminData(null);
      setBadgeAdminError("");
      setMemberBadgeState(null);
      setHiddenBadgeTypes([]);
      setMemberBadgeError("");
      setShopItems([]);
      setShopRoles([]);
      resetShopForm();
    } catch (requestError) {
      setError(errorText(requestError));
    }
  }

  if (busy) {
    return <main className="loading-screen"><span className="brand-mark">F</span><p>Loading your economy...</p></main>;
  }

  if (!auth) {
    return (
      <main className="login-screen">
        <div className="login-card">
          <span className="brand-mark">F</span>
          <p className="eyebrow">FIHCOIN ECONOMY</p>
          <h1>Your server.<br /><span>Your balance.</span></h1>
          <p className="muted">Sign in with Discord to see your Fihcoin profile, accounts, and transaction history.</p>
          {(loginMessage || error) && <div className="alert error">{loginMessage || error}</div>}
          <a className="button primary full" href={`${API_URL}/auth/login`}>Continue with Discord <span>↗</span></a>
          <p className="login-foot">Available to members of the configured Fihcoin server.</p>
        </div>
        <div className="login-orbit orbit-one" />
        <div className="login-orbit orbit-two" />
      </main>
    );
  }

  if (!dashboard) {
    return (
      <main className="loading-screen">
        <span className="brand-mark">F</span>
        <p>{error || "Your session is active, but dashboard data could not be loaded."}</p>
        <button className="button primary" onClick={() => void loadPage(pageOffset)}>Retry</button>
        <button className="button secondary" onClick={() => void signOut()}>Sign out</button>
      </main>
    );
  }

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <a className="wordmark" href="#"><span className="brand-mark small">F</span><span>fihcoin<small>ECONOMY</small></span></a>
        <div className="nav-label">YOUR SPACE</div>
        <a className="nav-item active" href="#overview"><span className="nav-icon">◈</span> Overview</a>
        <a className="nav-item" href="#activity"><span className="nav-icon">↗</span> Transactions</a>
        {(auth.is_admin || auth.can_manage_balance_command_roles || auth.can_manage_shop) && <div className="nav-label admin-label">MANAGEMENT</div>}
        {auth.is_admin && <a className="nav-item" href="#admin"><span className="nav-icon">⌘</span> Admin console</a>}
        {auth.is_admin && <a className="nav-item" href="#bank-admin"><span className="nav-icon">🏦</span> Bank</a>}
        {auth.is_admin && <a className="nav-item" href="#badge-admin"><span className="nav-icon">🏅</span> Badges</a>}
        {auth.can_manage_shop && <a className="nav-item" href="#shop"><span className="nav-icon">🛍</span> Shop management</a>}
        {auth.can_manage_balance_command_roles && <a className="nav-item" href="#balance-access"><span className="nav-icon">⌘</span> Access control</a>}
        <div className="sidebar-bottom">
          <div className="server-chip"><span className="status-dot" /> Connected to your server</div>
          <button className="nav-item logout-button" onClick={() => void signOut()}><span className="nav-icon">↪</span> Sign out</button>
        </div>
      </aside>

      <section className="main-content">
        <header className="topbar">
          <div><p className="eyebrow">MEMBER DASHBOARD</p><h2>Overview</h2></div>
          <div className="user-chip">
            {dashboard.user.avatar_url ? <img src={dashboard.user.avatar_url} alt="" /> : <span className="avatar-fallback">{dashboard.user.name.slice(0, 1).toUpperCase()}</span>}
            <span><strong>{dashboard.user.name}</strong><small>#{dashboard.user.id}</small></span>
          </div>
        </header>

        {error && <div className="alert error page-alert">{error}</div>}
        {notice && <div className="alert success page-alert">{notice}</div>}

        <section id="overview" className="welcome-row">
          <div><p className="eyebrow">YOUR FIHCOIN PROFILE</p><h1>Good to see you, {dashboard.user.name.split(" ")[0]}.</h1><p className="muted">A clear view of your wallet and activity.</p></div>
          <div className="rank-pill"><span>♧</span><div><small>SERVER RANK</small><strong>#{dashboard.rank}</strong></div></div>
        </section>

        <section className="balance-grid">
          <article className="balance-card featured">
            <div className="card-top"><span className="balance-icon wallet-icon">↗</span><span className="card-caption">YOUR WALLET</span><span className="card-dot" /></div>
            <strong className="balance-amount">{money(dashboard.wallet)}</strong>
            <div className="balance-foot"><span>Ready to spend</span><span className="balance-symbol">FC</span></div>
          </article>
        </section>

        <section className="details-grid">
          <article className="panel profile-panel">
            <div className="panel-heading"><div><p className="eyebrow">MEMBER PROFILE</p><h3>Your account</h3></div><span className="panel-symbol">◌</span></div>
            <div className="profile-details">
              <div><span>Discord account</span><strong>{dashboard.user.username}</strong></div>
              <div><span>Joined economy</span><strong>{date(dashboard.account_created_at)}</strong></div>
              <div><span>Transactions</span><strong>{dashboard.transaction_count.toLocaleString()}</strong></div>
              <div><span>Server rank</span><strong>#{dashboard.rank}</strong></div>
            </div>
          </article>
          <article className="panel activity-summary">
            <div className="panel-heading"><div><p className="eyebrow">ACTIVITY</p><h3>Economy snapshot</h3></div><span className="panel-symbol">⌁</span></div>
            <div className="snapshot-total">{dashboard.transaction_count.toLocaleString()}<span> total transactions</span></div>
            <p className="muted">Your wallet is your Fihcoin balance. Shared bank vaults are managed separately.</p>
            <a className="text-link" href="#activity">View transaction history <span>→</span></a>
          </article>
        </section>

        <section className="panel bank-management">
          <div className="panel-heading">
            <div><p className="eyebrow">SHARED BANK</p><h3>{bankProfile ? bankProfile.name : "Create your bank"}</h3></div>
            <span className="panel-symbol">▤</span>
          </div>
          {bankProfile && <div className="bank-profile-preview">
            {bankProfile.banner_url && <img className="bank-banner-preview" src={imageUrl(bankProfile.banner_url)} alt={`${bankProfile.name} banner`} />}
            <div className="bank-profile-meta">
              <div><strong>{bankProfile.name}</strong><p>{bankProfile.description || "No description yet."}</p><small>{bankProfile.is_owner ? "You own this bank" : `Owned by Discord member ${bankProfile.owner_id}`} · Shared vault {money(bankProfile.balance)}</small></div>
              {bankProfile.logo_url && <img className="bank-logo-preview" src={imageUrl(bankProfile.logo_url)} alt={`${bankProfile.name} profile image`} />}
            </div>
          </div>}
          {!bankProfile || bankProfile.is_owner ? <>
            <p className="muted">{bankProfile ? "Update your bank name, description, banner, or logo. Uploaded images are stored with your bank profile." : "Create a shared bank. You become its owner and can invite members from Discord."}</p>
            <form className="bank-form" onSubmit={(event) => void saveBankProfile(event)}>
              <label>Bank name<input value={bankName} onChange={(event) => setBankName(event.target.value)} minLength={2} maxLength={32} placeholder="A unique bank name" required /></label>
              <label>Description<textarea value={bankDescription} onChange={(event) => setBankDescription(event.target.value)} maxLength={500} placeholder="Optional description, up to 500 characters" /></label>
              <div className="form-grid">
                <label>Banner image<input type="file" accept="image/png,image/jpeg,image/gif,image/webp" onChange={(event) => setBankBanner(event.target.files?.[0] || null)} /><small>Center-cropped to a 21:9 ratio.{bankProfile?.banner_url ? " Choose a new file to replace the current banner." : ""}</small></label>
                <label>Logo / profile image<input type="file" accept="image/png,image/jpeg,image/gif,image/webp" onChange={(event) => setBankLogo(event.target.files?.[0] || null)} />{bankProfile?.logo_url && <small>Choose a new file to replace the current logo.</small>}</label>
              </div>
              <div className="form-actions"><span>PNG, JPEG, GIF, or WebP · 8 MB max each</span><button className="button primary" type="submit" disabled={saving}>{saving ? "Saving..." : bankProfile ? "Save profile" : "Create bank"}</button></div>
            </form>
            {bankProfile && <form className="bank-disband-form" onSubmit={(event) => void disbandOwnBank(event)}>
              <div><strong>Disband bank</strong><small>Its shared vault must be empty. This also removes its membership and invitations.</small></div>
              <label>Type <b>{bankProfile.name}</b> to confirm<input value={disbandConfirmation} onChange={(event) => setDisbandConfirmation(event.target.value)} required /></label>
              <button className="button danger" type="submit" disabled={saving}>{saving ? "Working..." : "Disband bank"}</button>
            </form>}
          </> : <p className="muted">You are a member of this bank. Bank profile changes and disbanding are available to its owner in the dashboard.</p>}
        </section>


        {memberBadgeState && memberBadgeState.assigned_badges.length > 0 && <section className="panel lookup-panel">
          <div className="panel-heading">
            <div><p className="eyebrow">PROFILE PRESENTATION</p><h3>Your badges</h3></div>
            <span className="panel-symbol">🏅</span>
          </div>
          <p className="muted">These are the badges assigned to you. Choose which ones appear beside your name in the Discord <code>/balance</code> and <code>/profile</code> commands. You cannot grant or remove badges here.</p>
          <form className="bank-form" onSubmit={(event) => void saveMemberBadgePreferences(event)}>
            <div className="form-grid">
              {memberBadgeState.assigned_badges.map((badge) => {
                const isVisible = !hiddenBadgeTypes.includes(badge.type);
                return <label className="economy-test-toggle" key={badge.type}>
                  <input
                    type="checkbox"
                    checked={isVisible}
                    onChange={(event) => setHiddenBadgeTypes((current) =>
                      event.target.checked
                        ? current.filter((type) => type !== badge.type)
                        : [...current, badge.type]
                    )}
                  />
                  <span><strong>{badge.emoji} {badge.label}</strong><small>{isVisible ? "Shown beside your Discord name." : "Hidden from your Discord profile display."}</small></span>
                </label>;
              })}
            </div>
            <div className="form-actions"><span>{memberBadgeState.assigned_badges.length} assigned badge(s)</span><button className="button primary" type="submit" disabled={saving}>{saving ? "Saving..." : "Save display preferences"}</button></div>
          </form>
        </section>}
        {memberBadgeError && <div className="alert error page-alert">Could not load your badge settings: {memberBadgeError}</div>}

        <section id="activity" className="panel history-panel">
          <div className="panel-heading history-heading"><div><p className="eyebrow">LATEST ACTIVITY</p><h3>Transaction history</h3></div><span className="history-count">{transactions?.total ?? 0} records</span></div>
          {!transactions?.items.length ? <div className="empty-state"><span>◌</span><strong>No transactions yet</strong><p>Your economy activity will appear here.</p></div> : (
            <div className="table-scroll">
              <table><thead><tr><th>TRANSACTION</th><th>DETAIL</th><th>DATE</th><th className="align-right">AMOUNT</th></tr></thead>
                <tbody>{transactions.items.map((item) => {
                  const outgoing = item.sender_id === dashboard.user.id;
                  return <tr key={item.id}>
                    <td><span className={`transaction-type ${outgoing ? "outgoing" : "incoming"}`}>{outgoing ? "↗" : "↙"}</span><strong>{item.type.replaceAll("_", " ")}</strong></td>
                    <td className="transaction-note">{item.note || "—"}</td>
                    <td className="date-cell">{date(item.created_at)}</td>
                    <td className={`amount-cell ${outgoing ? "negative" : "positive"}`}>{outgoing ? "−" : "+"}{money(item.amount)}</td>
                  </tr>;
                })}</tbody>
              </table>
            </div>
          )}
          {transactions && transactions.total > transactions.limit && <div className="pagination"><button disabled={pageOffset === 0} onClick={() => void loadPage(Math.max(0, pageOffset - transactions.limit))}>← Newer</button><span>{pageOffset + 1}–{Math.min(pageOffset + transactions.items.length, transactions.total)} of {transactions.total}</span><button disabled={pageOffset + transactions.limit >= transactions.total} onClick={() => void loadPage(pageOffset + transactions.limit)}>Older →</button></div>}
        </section>

        {auth.is_admin && <section id="admin" className="admin-section">
          <div className="section-title"><div><p className="eyebrow">SERVER MANAGEMENT</p><h2>Admin console</h2></div><span className="admin-badge">ADMIN ACCESS</span></div>
          {overview && <div className="admin-stats">
            <article><span>REGISTERED MEMBERS</span><strong>{overview.members.toLocaleString()}</strong><small>Players with economy profiles</small></article>
            <article><span>TOTAL CIRCULATION</span><strong>{money(overview.circulation)}</strong><small>Member wallets and shared vaults</small></article>
            <article><span>SHARED BANK VAULTS</span><strong>{money(overview.shared_bank_total)}</strong><small>Funds held in shared banks</small></article>
            <article><span>TRANSACTIONS · 24H</span><strong>{overview.transactions_24h.toLocaleString()}</strong><small>{money(overview.volume_24h)} transaction volume</small></article>
          </div>}

          <article id="bank-admin" className="panel lookup-panel">
            <div className="panel-heading">
              <div><p className="eyebrow">BANK OPERATIONS</p><h3>Bank controls</h3></div>
              <span className="admin-badge">{bankControls?.bank_enabled ? "BANK ONLINE" : "BANK SHUT DOWN"}</span>
            </div>
            <p className="muted">Control the shared-bank system for this server. Shutting down or placing the bank in maintenance mode blocks banking commands and new changes; existing balances, memberships, and transaction history are preserved.</p>
            {bankControlsError
              ? <div className="alert error"><span>Could not load bank controls: {bankControlsError}</span><button className="button secondary" type="button" onClick={() => void reloadBankControls()}>Retry</button></div>
              : bankControls ? <>
                <form className="bank-form" onSubmit={(event) => void saveBankControls(event)}>
                  <div className="form-grid">
                    <label className="economy-test-toggle">
                      <input type="checkbox" checked={bankControls.bank_enabled} onChange={(event) => {
                        if (!event.target.checked && !window.confirm("Shut down the bank system? Bank commands will be blocked, but balances and records will remain untouched.")) return;
                        setBankControls({ ...bankControls, bank_enabled: event.target.checked });
                      }} />
                      <span><strong>Bank system enabled</strong><small>{bankControls.bank_enabled ? "Members can use the bank system, subject to the controls below." : "Emergency shutdown is enabled. All bank commands are blocked."}</small></span>
                    </label>
                    <label className="economy-test-toggle">
                      <input type="checkbox" checked={bankControls.maintenance_enabled} onChange={(event) => setBankControls({ ...bankControls, maintenance_enabled: event.target.checked })} />
                      <span><strong>Maintenance mode</strong><small>{bankControls.maintenance_enabled ? "Bank commands are temporarily paused." : "Maintenance mode is off."}</small></span>
                    </label>
                    <label className="economy-test-toggle">
                      <input type="checkbox" checked={bankControls.allow_creation} onChange={(event) => setBankControls({ ...bankControls, allow_creation: event.target.checked })} />
                      <span><strong>Allow bank creation</strong><small>Control whether members can create new banks.</small></span>
                    </label>
                    <label className="economy-test-toggle">
                      <input type="checkbox" checked={bankControls.allow_transfers} onChange={(event) => setBankControls({ ...bankControls, allow_transfers: event.target.checked })} />
                      <span><strong>Allow deposits and withdrawals</strong><small>Pause new transfers and owner approvals without changing existing vault balances.</small></span>
                    </label>
                    <label className="economy-test-toggle">
                      <input type="checkbox" checked={bankControls.allow_invitations} onChange={(event) => setBankControls({ ...bankControls, allow_invitations: event.target.checked })} />
                      <span><strong>Allow bank invitations</strong><small>Control sending and accepting bank invitations.</small></span>
                    </label>
                  </div>
                  <label>Maintenance message<textarea value={bankControls.maintenance_message} maxLength={500} onChange={(event) => setBankControls({ ...bankControls, maintenance_message: event.target.value })} placeholder="Message shown while maintenance mode is enabled" /></label>
                  <div className="form-actions"><span>Changes are logged to the admin audit history.</span><button className="button primary" type="submit" disabled={saving}>{saving ? "Saving..." : "Save bank settings"}</button></div>

                </form>
                <div className="access-role-list bank-verification">
                  <h4>Bank verification</h4>
                  <p className="muted">Verify an individual member and award Bank Verified or Bank Verified+. Verification is manual; bank membership alone never grants either badge.</p>
                  <form className="bank-form" onSubmit={(event) => void verifyBankMember(event)}>
                    <label>Member Discord ID<input value={bankVerificationUserId} onChange={(event) => setBankVerificationUserId(event.target.value)} inputMode="numeric" pattern="[0-9]{5,20}" maxLength={20} placeholder="Enter the member's Discord ID" required /></label>
                    <div className="form-grid">
                      <label className="economy-test-toggle"><input type="checkbox" checked={bankVerificationTypes.includes("bank-verified")} onChange={(event) => setBankVerificationTypes((current) => event.target.checked ? [...current.filter((type) => type !== "bank-verified"), "bank-verified"] : current.filter((type) => type !== "bank-verified"))} /><span><strong>🏦 Bank Verified</strong><small>Standard bank verification badge.</small></span></label>
                      <label className="economy-test-toggle"><input type="checkbox" checked={bankVerificationTypes.includes("bank-verified-plus")} onChange={(event) => setBankVerificationTypes((current) => event.target.checked ? [...current.filter((type) => type !== "bank-verified-plus"), "bank-verified-plus"] : current.filter((type) => type !== "bank-verified-plus"))} /><span><strong>💎 Bank Verified+</strong><small>Enhanced bank verification badge.</small></span></label>
                    </div>
                    <div className="form-actions"><span>{bankVerificationTypes.length} verification badge(s) selected</span><button className="button primary" type="submit" disabled={saving || !bankVerificationUserId.trim() || bankVerificationTypes.length === 0}>{saving ? "Saving..." : "Verify member"}</button></div>
                  </form>
                  <h4>Individual bank verifications</h4>
                  {(badgeAdminData?.assignments.filter((item) => item.target_type === "user" && item.badge_type.startsWith("bank-verified")) || []).length === 0
                    ? <p className="muted">No individual bank verification badges assigned yet.</p>
                    : badgeAdminData?.assignments.filter((item) => item.target_type === "user" && item.badge_type.startsWith("bank-verified")).map((assignment) => <div className="access-role-row" key={assignment.id}>
                        <span><strong>{assignment.badge_emoji} {assignment.badge_label}</strong><small>{assignment.target_name} · ID {assignment.target_id}</small></span>
                        <button className="button danger" type="button" onClick={() => void revokeBadge(assignment)} disabled={saving}>Revoke</button>
                      </div>)}
                </div>
              </> : <p className="muted">Loading bank controls…</p>}
          </article>

          <article id="badge-admin" className="panel lookup-panel">
            <div className="panel-heading">
              <div><p className="eyebrow">BADGE ASSIGNMENTS</p><h3>Manage member badges</h3></div>
              <span className="panel-symbol">🏅</span>
            </div>
            <p className="muted">Grant one or more badges to an individual member or everyone with a selected Discord role. Only authorized Admin Console users can assign or revoke badges; members can only change their own display preferences.</p>
            {badgeAdminError
              ? <div className="alert error"><span>Could not load badges: {badgeAdminError}</span><button className="button secondary" type="button" onClick={() => void reloadAdminBadges()}>Retry</button></div>
              : badgeAdminData ? <>
                <form className="bank-form" onSubmit={(event) => void assignBadges(event)}>
                  <div className="form-grid">
                    <label>Assign to
                      <select value={badgeTargetType} onChange={(event) => {
                        setBadgeTargetType(event.target.value as "user" | "role");
                        setBadgeTargetId("");
                      }}>
                        <option value="user">Individual member</option>
                        <option value="role">Discord role</option>
                      </select>
                    </label>
                    {badgeTargetType === "role"
                      ? <label>Discord role
                          <select value={badgeTargetId} onChange={(event) => setBadgeTargetId(event.target.value)} required>
                            <option value="">Choose a server role</option>
                            {badgeAdminData.roles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
                          </select>
                        </label>
                      : <label>Member Discord ID
                          <input value={badgeTargetId} onChange={(event) => setBadgeTargetId(event.target.value)} inputMode="numeric" pattern="[0-9]{5,20}" maxLength={20} placeholder="Enter the member's Discord ID" required />
                          <small>The member must belong to this Discord server.</small>
                        </label>}
                  </div>
                  <div className="access-role-list">
                    <h4>Select badge types</h4>
                    <div className="form-grid">
                      {badgeAdminData.types.map((badge) => <label className="economy-test-toggle" key={badge.type}>
                        <input
                          type="checkbox"
                          checked={selectedBadgeTypes.includes(badge.type)}
                          onChange={(event) => setSelectedBadgeTypes((current) =>
                            event.target.checked
                              ? [...current, badge.type]
                              : current.filter((type) => type !== badge.type)
                          )}
                        />
                        <span><strong>{badge.emoji} {badge.label}</strong><small>{badge.type}</small></span>
                      </label>)}
                    </div>
                  </div>
                  <div className="form-actions"><span>{selectedBadgeTypes.length} badge type(s) selected</span><button className="button primary" type="submit" disabled={saving || !badgeTargetId.trim() || selectedBadgeTypes.length === 0}>{saving ? "Saving..." : "Assign badges"}</button></div>
                </form>

                <div className="access-role-list">
                  <h4>Badge icon artwork</h4>
                  <p className="muted">Import your Discord Badges List ZIP. Supported PNGs: administrator, moderator, tester, verified, and verifiedplus. Bank Verified uses the Verified artwork, and Bank Verified+ uses Verified Plus artwork.</p>
                  <form className="bank-form" onSubmit={(event) => void uploadBadgeAssets(event)}>
                    <label>Badge icon ZIP<input type="file" accept=".zip,application/zip" onChange={(event) => setBadgeAssetArchive(event.target.files?.[0] || null)} required /></label>
                    <div className="form-actions"><span>{Object.keys(badgeAdminData.assets || {}).length} of 7 badge artworks stored</span><button className="button secondary" type="submit" disabled={saving || !badgeAssetArchive}>{saving ? "Importing..." : "Import badge ZIP"}</button></div>
                  </form>
                </div>
                <div className="access-role-list shop-item-list">
                  <h4>Current assignments</h4>
                  {badgeAdminData.assignments.length === 0
                    ? <p className="muted">No badges have been assigned yet.</p>
                    : badgeAdminData.assignments.map((assignment) => <div className="access-role-row" key={assignment.id}>
                        <span><strong>{assignment.badge_emoji} {assignment.badge_label}</strong><small>{assignment.target_type === "role" ? "Discord role" : "Individual member"} · {assignment.target_name} · ID {assignment.target_id}</small></span>
                        <button className="button danger" type="button" onClick={() => void revokeBadge(assignment)} disabled={saving}>{saving ? "Saving..." : "Revoke"}</button>
                      </div>)}
                </div>
              </> : <p className="muted">Loading badge management…</p>}
          </article>
          <article className="panel lookup-panel">
            <div className="panel-heading"><div><p className="eyebrow">MEMBER TOOLS</p><h3>Member lookup</h3></div><span className="panel-symbol">⌕</span></div>
            <p className="muted">Search current server members by name or Discord ID. You can set an exact wallet balance.</p>
            <form className="search-form" onSubmit={(event) => void searchMembers(event)}>
              <span>⌕</span><input value={search} onChange={(event) => setSearch(event.target.value)} minLength={2} placeholder="Search a name or Discord ID..." required /><button className="button primary" type="submit">Search</button>
            </form>
            {members.length > 0 && <div className="member-results">{members.map((member) => <button key={member.id} className={`member-row ${selected?.id === member.id ? "selected" : ""}`} onClick={() => selectAdminMember(member)}>
              {member.avatar_url ? <img src={member.avatar_url} alt="" /> : <span className="avatar-fallback">{member.name.slice(0, 1).toUpperCase()}</span>}
              <span className="member-name"><strong>{member.name}</strong><small>{member.username} · {member.id}{member.bank_name ? ` · ${member.bank_name}` : " · no bank"}</small></span>
              <span className="member-balance">{money(member.wallet)}<small>wallet</small></span>
              <span className="chevron">›</span>
            </button>)}</div>}
            {selected && <form className="balance-form" onSubmit={(event) => void setExactBalance(event)}>
              <div className="form-heading"><div><p className="eyebrow">SET EXACT BALANCE</p><h4>{selected.name}</h4></div><button className="icon-button" type="button" aria-label="Close member selection" onClick={() => setSelected(null)}>×</button></div>
              <label>New wallet balance <span className="input-suffix">FC</span><input type="number" min="0" max="999999999999999999.99" step="0.01" value={balance} onChange={(event) => setBalance(event.target.value)} required /></label>
              <label>Reason for this adjustment<input value={reason} onChange={(event) => setReason(event.target.value)} minLength={1} maxLength={500} placeholder="Required for the audit log" required /></label>
              <div className="form-actions"><span>Previous: {money(selected.wallet)}</span><button className="button primary" type="submit" disabled={saving}>{saving ? "Saving..." : "Set balance"}</button></div>
            </form>}
            {selected && <form className="balance-form bank-switch-form" onSubmit={(event) => void reassignBank(event)}>
              <div className="form-heading"><div><p className="eyebrow">BANK MEMBERSHIP</p><h4>Move {selected.name}</h4></div></div>
              <p className="muted">Admin-only reassignment. Wallets and shared vault funds are unchanged; the member will be notified by Discord DM.</p>
              <label>Destination bank<select value={selectedBankId} onChange={(event) => setSelectedBankId(event.target.value)} required>
                <option value="">Choose a bank</option>
                {banks.map((bank) => <option key={bank.id} value={bank.id}>{bank.name} · {bank.member_count} members</option>)}
              </select></label>
              {selected.bank_name && <small className="current-bank">Current bank: {selected.bank_name}</small>}
              <div className="form-actions"><span>{selected.bank_id ? "Switch bank membership" : "Assign to a bank"}</span><button className="button primary" type="submit" disabled={saving || !selectedBankId}>{saving ? "Moving..." : "Move member"}</button></div>
            </form>}
            {selected && <div className="balance-form shop-inventory-admin">
              <div className="form-heading"><div><p className="eyebrow">SHOP RECEIPTS</p><h4>{selected.name}'s purchases</h4></div></div>
              {memberShopPurchasesLoading
                ? <p className="muted">Loading purchase receipts...</p>
                : memberShopPurchasesError
                  ? <div className="alert error"><span>{memberShopPurchasesError}</span><button className="button secondary" type="button" onClick={() => void loadMemberShopPurchases(selected.id)}>Retry</button></div>
                  : memberShopPurchases.length === 0
                    ? <p className="muted">No shop purchases found.</p>
                    : <div className="access-role-list">{memberShopPurchases.map((purchase) => <div className="shop-purchase-admin-row" key={purchase.receipt_id}>
                        <div>
                          <strong>{purchase.item_emoji} {purchase.item_name}</strong>
                          <small>Receipt {purchase.receipt_id} · {money(purchase.price_paid)} · {purchase.created_at ? date(purchase.created_at) : "Purchase date unavailable"}</small>
                          <small>{purchase.is_removed
                            ? `Removed · ${purchase.removal_refunded ? "refund issued" : "no refund"} · Role ${purchase.role_revocation_status}`
                            : `Role grant: ${purchase.role_fulfillment_status}`}</small>
                          {purchase.removal_reason && <small>Removal reason: {purchase.removal_reason}</small>}
                        </div>
                        {purchase.is_removed
                          ? ["failed", "pending"].includes(purchase.role_revocation_status)
                            ? <button className="button secondary" type="button" onClick={() => void retryShopRoleRevocation(purchase)} disabled={removingPurchaseId === purchase.receipt_id}>{removingPurchaseId === purchase.receipt_id ? "Retrying..." : "Retry role removal"}</button>
                            : <span className="shop-inactive">Removed</span>
                          : <div className="shop-item-actions">
                              <button className="button danger" type="button" onClick={() => void removeMemberShopPurchase(purchase, true)} disabled={removingPurchaseId === purchase.receipt_id}>{removingPurchaseId === purchase.receipt_id ? "Removing..." : "Remove + refund"}</button>
                              <button className="button secondary" type="button" onClick={() => void removeMemberShopPurchase(purchase, false)} disabled={removingPurchaseId === purchase.receipt_id}>Remove without refund</button>
                            </div>}
                      </div>)}</div>}
            </div>}
          </article>
        </section>}
        {auth.can_manage_shop && <section id="shop" className="admin-section">
          <div className="section-title"><div><p className="eyebrow">SHOP MANAGEMENT</p><h2>Fihcoin shop</h2></div><span className="admin-badge">BALANCE ROLE ACCESS</span></div>
          <article className="panel lookup-panel">
            <div className="panel-heading"><div><p className="eyebrow">CATALOG · STOCK · REWARDS</p><h3>{editingShopItem ? "Edit shop item" : "Create shop item"}</h3></div><span className="panel-symbol">🛍</span></div>
            <p className="muted">Only you and members with roles you assigned for `/add` and `/subtract` can manage this panel. Items are bought with wallet currency and added to the buyer’s inventory. A Discord role reward is optional; the bot must have Manage Roles permission and be higher than that role.</p>
            <form className="balance-form shop-item-form" onSubmit={(event) => void saveShopItem(event)}>
              <div className="form-grid">
                <label>Item name<input value={shopName} onChange={(event) => setShopName(event.target.value)} maxLength={80} required /></label>
                <label>Emoji<input value={shopEmoji} onChange={(event) => setShopEmoji(event.target.value)} maxLength={60} placeholder="🎁 or <:emoji_name:id>" required /></label>
                <label>Price <span className="input-suffix">FC</span><input type="number" min="0.01" step="0.01" value={shopPrice} onChange={(event) => setShopPrice(event.target.value)} required /></label>
                <label>Stock <span className="input-hint">Blank means unlimited</span><input type="number" min="0" max="2147483647" step="1" value={shopStock} onChange={(event) => setShopStock(event.target.value)} placeholder="Unlimited" /></label>
              </div>
              <label>Description<textarea value={shopDescription} onChange={(event) => setShopDescription(event.target.value)} maxLength={500} rows={3} /></label>
              <label>Optional item image<input
                key={shopImage?.name || "shop-image"}
                type="file"
                accept="image/png,image/jpeg,image/gif,image/webp"
                onChange={(event) => {
                  setShopImage(event.target.files?.[0] || null);
                  setRemoveShopImage(false);
                }}
              /></label>
              {(shopImagePreview || (editingShopItem?.image_url && !removeShopImage)) && <div className="shop-image-preview">
                <img
                  src={shopImagePreview || imageUrl(editingShopItem?.image_url || "")}
                  alt={`${shopName || "Shop item"} preview`}
                />
              </div>}
              {editingShopItem?.image_url && <label className="shop-image-remove">
                <input
                  type="checkbox"
                  checked={removeShopImage}
                  onChange={(event) => {
                    setRemoveShopImage(event.target.checked);
                    if (event.target.checked) setShopImage(null);
                  }}
                />
                Remove current item image
              </label>}
              <label>Optional Discord role reward<select value={shopRoleId} onChange={(event) => setShopRoleId(event.target.value)}>
                <option value="">No role reward</option>
                {shopRoles.map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
              </select></label>
              {shopRoles.length === 0 && <p className="muted shop-role-hint">No assignable roles found. The bot needs Manage Roles permission, and its highest role must be above the role reward.</p>}
              <div className="form-actions"><span>{editingShopItem ? "Update listing" : "Add listing"}</span><div className="shop-form-actions">
                {editingShopItem && <button className="button secondary" type="button" onClick={resetShopForm}>Cancel</button>}
                <button className="button primary" type="submit" disabled={saving}>{saving ? "Saving..." : editingShopItem ? "Save changes" : "Create item"}</button>
              </div></div>
            </form>
            <div className="access-role-list shop-item-list">
              <h4>Shop catalog</h4>
              {shopItems.length === 0 ? <p className="muted">No items yet. Create an item above to start the shop.</p> : shopItems.map((item) => <div className="shop-item-row" key={item.id}>
                {item.image_url && <img className="shop-item-thumbnail" src={imageUrl(item.image_url)} alt="" />}
                <div className="shop-item-summary">
                  <strong>{item.emoji} {item.name} {!item.is_active && <span className="shop-inactive">(inactive)</span>}</strong>
                  <small>{money(item.price)} · {item.stock === null ? "Unlimited stock" : `${item.stock.toLocaleString()} in stock`} · {item.role_id ? `Role: ${item.role_name || item.role_id}` : "No Discord role reward"}</small>
                  {item.description && <small>{item.description}</small>}
                </div>
                <div className="shop-item-actions">
                  <button className="button secondary" type="button" onClick={() => editShopItem(item)} disabled={saving}>Edit</button>
                  {item.is_active
                    ? <button className="button danger" type="button" onClick={() => void setShopItemActive(item, false)} disabled={saving}>Remove</button>
                    : <button className="button primary" type="button" onClick={() => void setShopItemActive(item, true)} disabled={saving}>Reactivate</button>}
                </div>
              </div>)}
            </div>
          </article>
        </section>}
        {auth.can_manage_balance_command_roles && <section id="balance-access" className="admin-section">
          <div className="section-title"><div><p className="eyebrow">COMMAND PERMISSIONS</p><h2>Access control</h2></div><span className="admin-badge">OWNER CONTROL</span></div>
          <article className="panel lookup-panel">
            <div className="panel-heading"><div><p className="eyebrow">/ADD · /SUBTRACT</p><h3>Assign Discord roles</h3></div><span className="panel-symbol">⌘</span></div>
            <p className="muted">Only your Discord account and members with an assigned role can change balances using these commands. Discord administrators do not receive access automatically. Only your account can change this list.</p>
            {commandRolesError && <div className="alert error">
              <span>Could not load Discord roles: {commandRolesError}</span>
              <button className="button secondary" type="button" onClick={() => void reloadCommandRoles()}>Retry</button>
            </div>}
            <form className="search-form" onSubmit={(event) => void assignCommandRole(event)}>
              <select aria-label="Role to authorize" value={roleToAssign} onChange={(event) => setRoleToAssign(event.target.value)} required>
                <option value="">Choose a server role</option>
                {commandRoles.filter((role) => !role.assigned).map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
              </select>
              <button className="button primary" type="submit" disabled={saving || !roleToAssign}>{saving ? "Saving..." : "Allow role"}</button>
            </form>
            <div className="access-role-list">
              <h4>Roles with balance access</h4>
              {commandRolesError
                ? <p className="muted">Role access could not be checked. Retry loading the roles above.</p>
                : !commandRoles.some((role) => role.assigned)
                  ? <p className="muted">No roles assigned. Only your account can use `/add` and `/subtract`.</p>
                  : commandRoles.filter((role) => role.assigned).map((role) => <div className="access-role-row" key={role.id}>
                <span><strong>{role.name}</strong><small>{role.id}</small></span>
                <button className="button danger" type="button" onClick={() => void revokeCommandRole(role)} disabled={saving}>{saving ? "Saving..." : "Remove access"}</button>
              </div>)}
            </div>
          </article>
          <article className="panel lookup-panel">
            <div className="panel-heading"><div><p className="eyebrow">BETA TESTING</p><h3>Member economy command access</h3></div><span className="panel-symbol">◉</span></div>
            <p className="muted">When enabled, only your account and members with an assigned tester role can use `/balance`, `/daily`, `/give`, `/shop`, and `/inventory`. Turn it off to make those commands available to everyone. This setting does not affect `/add` or `/subtract`.</p>
            {economyTestAccess
              ? <label className="economy-test-toggle">
                  <input
                    type="checkbox"
                    checked={economyTestAccess.enabled}
                    onChange={(event) => void setEconomyTestAccessEnabled(event.target.checked)}
                    disabled={saving}
                  />
                  <span><strong>Limit commands to beta testers</strong><small>{economyTestAccess.enabled ? "Tester-only mode is enabled." : "Commands are currently public."}</small></span>
                </label>
              : <div className="alert error">
                  <span>Could not check member economy access: {economyTestAccessError || "status unavailable"}.</span>
                  <button className="button secondary" type="button" onClick={() => void reloadEconomyTestAccess()}>Retry</button>
                </div>}
            {economyTestAccess && <>
              <form className="search-form" onSubmit={(event) => void assignTesterRole(event)}>
                <select aria-label="Role to authorize for beta testing" value={testerRoleToAssign} onChange={(event) => setTesterRoleToAssign(event.target.value)} required>
                  <option value="">Choose a tester role</option>
                  {economyTestAccess.roles.filter((role) => !role.assigned).map((role) => <option key={role.id} value={role.id}>{role.name}</option>)}
                </select>
                <button className="button primary" type="submit" disabled={saving || !testerRoleToAssign}>{saving ? "Saving..." : "Allow role"}</button>
              </form>
              <div className="access-role-list">
                <h4>Assigned tester roles</h4>
                {!economyTestAccess.roles.some((role) => role.assigned) ? <p className="muted">No tester roles assigned. Only your account can use these commands while tester-only mode is enabled.</p> : economyTestAccess.roles.filter((role) => role.assigned).map((role) => <div className="access-role-row" key={role.id}>
                  <span><strong>{role.name}</strong><small>{role.id}</small></span>
                  <button className="button danger" type="button" onClick={() => void revokeTesterRole(role)} disabled={saving}>{saving ? "Saving..." : "Remove access"}</button>
                </div>)}
              </div>
            </>}
          </article>
          <article className="panel lookup-panel">
            <div className="panel-heading"><div><p className="eyebrow">AUDIT & ECONOMY</p><h3>Logging destination</h3></div><span className="panel-symbol">↗</span></div>
            <p className="muted">Send admin audit actions, wallet transactions, and shared-bank activity to a server channel. Logging is optional and begins when you select a channel.</p>
            {economyLogging
              ? <form className="bank-form" onSubmit={(event) => void saveEconomyLogging(event)}>
                  <label>Logging channel
                    <select
                      value={economyLogging.channel_id || ""}
                      onChange={(event) => setEconomyLogging({ ...economyLogging, channel_id: event.target.value || null })}
                    >
                      <option value="">Disabled</option>
                      {economyLogging.channels.map((channel) => <option key={channel.id} value={channel.id}>#{channel.name}</option>)}
                    </select>
                  </label>
                  <label>Delivery method
                    <select
                      value={economyLogging.delivery_method}
                      onChange={(event) => setEconomyLogging({
                        ...economyLogging,
                        delivery_method: event.target.value as "bot" | "webhook",
                      })}
                    >
                      <option value="bot">Bot message</option>
                      <option value="webhook">Webhook</option>
                    </select>
                    <small>Bot mode needs View Channel and Send Messages. Webhook mode creates or reuses a Fihcoin Economy Logs webhook and needs Manage Webhooks.</small>
                  </label>
                  <div className="form-actions"><span>{economyLogging.channel_id ? "Logs are delivered automatically." : "No logging channel selected."}</span><button className="button primary" type="submit" disabled={saving}>{saving ? "Saving..." : "Save logging"}</button></div>
                </form>
              : <div className="alert error">
                  <span>Could not load logging settings: {economyLoggingError || "status unavailable"}.</span>
                  <button className="button secondary" type="button" onClick={() => void reloadEconomyLogging()}>Retry</button>
                </div>}
          </article>
          <article className="panel lookup-panel">
            <div className="panel-heading"><div><p className="eyebrow">ENGAGEMENT</p><h3>Challenges</h3></div><span className="panel-symbol">✦</span></div>
            <p className="muted">Choose where challenge announcements are posted, then create a Components V2 card with a title, in-game location, optional details, and an optional 21:9 banner. The designated manager can use <code>/edit-challenge</code> to award winners and participants; the challenge closes after rewards are submitted.</p>
            {challengeSettings
              ? <>
                  <form className="bank-form challenge-channel-form" onSubmit={(event) => void saveChallengeChannel(event)}>
                    <label>Challenge channel
                      <select
                        value={challengeSettings.channel_id || ""}
                        onChange={(event) => setChallengeSettings({
                          ...challengeSettings,
                          channel_id: event.target.value || null,
                        })}
                      >
                        <option value="">Disabled</option>
                        {challengeSettings.channels.map((channel) => <option key={channel.id} value={channel.id}>#{channel.name}</option>)}
                      </select>
                    </label>
                    <div className="form-actions"><span>{challengeSettings.channel_id ? "Ready to publish challenges." : "Choose a channel to enable publishing."}</span><button className="button primary" type="submit" disabled={saving}>{saving ? "Saving..." : "Save channel"}</button></div>
                  </form>
                  <form className="bank-form challenge-create-form" onSubmit={(event) => void createChallenge(event)}>
                    <label>Title<input value={challengeTitle} onChange={(event) => setChallengeTitle(event.target.value)} maxLength={100} required placeholder="e.g. Find the hidden cache" /></label>
                    <label>In-game location<input value={challengeLocation} onChange={(event) => setChallengeLocation(event.target.value)} maxLength={150} required placeholder="e.g. The old lighthouse" /></label>
                    <label>Description<textarea value={challengeDescription} onChange={(event) => setChallengeDescription(event.target.value)} maxLength={1000} placeholder="Optional instructions or extra details" /></label>
                    <label>Banner<input type="file" accept="image/png,image/jpeg,image/gif,image/webp" onChange={(event) => setChallengeBanner(event.target.files?.[0] || null)} /><small>Optional PNG, JPEG, GIF, or WebP · 8 MB max · center-cropped to 21:9</small></label>
                    {challengeBannerPreview && <div className="challenge-banner-preview"><img src={challengeBannerPreview} alt="Challenge banner preview" /></div>}
                    <div className="form-actions"><span>Publishes to the selected channel.</span><button className="button primary" type="submit" disabled={saving || !challengeSettings.channel_id}>{saving ? "Publishing..." : "Create challenge"}</button></div>
                  </form>
                  <div className="access-role-list challenge-history">
                    <div className="challenge-history-heading"><h4>Recent challenges</h4><button className="button secondary" type="button" onClick={() => void reloadChallengeData()} disabled={saving}>Refresh</button></div>
                    {challenges.length === 0
                      ? <p className="muted">No challenges created yet.</p>
                      : challenges.map((challenge) => <div className="challenge-admin-row" key={challenge.id}>
                          <div><strong>{challenge.title}</strong><small>{challenge.location} · {challenge.created_at ? date(challenge.created_at) : "Just created"}</small></div>
                          <span className={challenge.completed_at ? "challenge-completed" : challenge.published_at ? "challenge-published" : "challenge-pending"}>{challenge.completed_at ? "Completed" : challenge.published_at ? "Active" : "Pending"}</span>
                          {challenge.publish_error && <small className="challenge-publish-error">{challenge.publish_error}</small>}
                        </div>)}
                  </div>
                </>
              : <div className="alert error">
                  <span>Could not load challenges: {challengeSettingsError || "status unavailable"}.</span>
                  <button className="button secondary" type="button" onClick={() => void reloadChallengeData()}>Retry</button>
                </div>}
          </article>
        </section>}
        <footer className="page-footer"><span>FIHCOIN ECONOMY</span><span>Balances and history update from the live server economy.</span></footer>
      </section>
    </main>
  );
}
