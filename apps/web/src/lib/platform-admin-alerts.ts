/**
 * Operational alerts for Jongo platform admins (security incidents, scanner
 * failures, host maintenance).
 *
 * Recipients are resolved with the same rule as rbac.ts resolvePrincipal: a
 * live user whose role is super_admin/admin, who holds a PlatformAdmin grant,
 * or whose email is BOOTSTRAP_ADMIN_EMAIL. Nobody is hardcoded, so adding or
 * removing an admin in Jongo changes who is alerted.
 *
 * Each admin gets an in-app notification and a branded email unless they have
 * turned email notifications off. Never throws: an alert path that fails must
 * not take down the caller, so failures are counted and returned.
 */

import { renderTransactionalEmail, type EmailDetailRow, type EmailTone } from "./email-layout";
import { richMessageToEmailHtml, richMessageToPlainText } from "./rich-message";
import { sendTransactionalEmail } from "./email";
import { getDb } from "./db";

export type PlatformAdminRecipient = { userId: string; email: string };

export type PlatformAdminAlert = {
  subject: string;
  /** Rich text (rich-message.ts): blank-line paragraphs, **bold**, links. */
  message: string;
  tone?: EmailTone;
  badgeLabel?: string;
  rows?: EmailDetailRow[];
  callout?: { tone: EmailTone; title?: string; body: string };
  actionLinkLabel?: string;
  actionLinkUrl?: string;
};

export type PlatformAdminAlertResult = {
  recipientCount: number;
  inAppCreated: number;
  emailSentCount: number;
  emailFailedCount: number;
  emailSkippedCount: number;
  error?: string;
};

export async function resolvePlatformAdminRecipients(): Promise<PlatformAdminRecipient[]> {
  const db = await getDb();
  if (!db) return [];
  const seed = process.env.BOOTSTRAP_ADMIN_EMAIL?.trim().toLowerCase();
  const users: Array<{ id: string; email: string | null }> = await db.user.findMany({
    where: {
      deletedAt: null,
      OR: [
        { role: { in: ["super_admin", "admin"] } },
        { platformAdminGrant: { isNot: null } },
        ...(seed ? [{ email: { equals: seed, mode: "insensitive" as const } }] : [])
      ]
    },
    select: { id: true, email: true }
  });
  const seen = new Set<string>();
  const recipients: PlatformAdminRecipient[] = [];
  for (const user of users) {
    const email = user.email?.trim();
    if (!email || seen.has(user.id)) continue;
    seen.add(user.id);
    recipients.push({ userId: user.id, email });
  }
  return recipients;
}

export async function notifyPlatformAdmins(alert: PlatformAdminAlert): Promise<PlatformAdminAlertResult> {
  const result: PlatformAdminAlertResult = {
    recipientCount: 0,
    inAppCreated: 0,
    emailSentCount: 0,
    emailFailedCount: 0,
    emailSkippedCount: 0
  };
  try {
    const db = await getDb();
    if (!db) return { ...result, error: "Database unavailable" };

    const recipients = await resolvePlatformAdminRecipients();
    result.recipientCount = recipients.length;
    if (recipients.length === 0) return { ...result, error: "No platform admins found" };

    const actionLinkLabel = alert.actionLinkLabel && alert.actionLinkUrl ? alert.actionLinkLabel : null;
    const actionLinkUrl = actionLinkLabel ? alert.actionLinkUrl! : null;

    try {
      const created = await db.notification.createMany({
        data: recipients.map((r) => ({
          userId: r.userId,
          type: "general" as const,
          title: alert.subject,
          message: alert.message,
          actionLinkLabel,
          actionLinkUrl
        }))
      });
      result.inAppCreated = created?.count ?? recipients.length;
    } catch (error) {
      result.error = `In-app notification failed: ${error instanceof Error ? error.message : String(error)}`;
    }

    const prefs: Array<{ userId: string; emailNotificationsEnabled: boolean | null }> =
      await db.userProfileSettings.findMany({
        where: { userId: { in: recipients.map((r) => r.userId) } },
        select: { userId: true, emailNotificationsEnabled: true }
      });
    const optedOut = new Set(prefs.filter((p) => p.emailNotificationsEnabled === false).map((p) => p.userId));

    const tone = alert.tone ?? "info";
    const html = renderTransactionalEmail({
      preheader: alert.subject,
      badge: { tone, label: alert.badgeLabel ?? "Platform alert" },
      title: alert.subject,
      introHtml: richMessageToEmailHtml(alert.message),
      rows: alert.rows,
      callout: alert.callout,
      cta: actionLinkLabel && actionLinkUrl ? { label: actionLinkLabel, url: actionLinkUrl } : undefined,
      footnote: "You are receiving this because you are a Jongo platform admin."
    });
    const textParts = [richMessageToPlainText(alert.message)];
    if (alert.rows?.length) textParts.push(alert.rows.map((row) => `${row.label}: ${row.value}`).join("\n"));
    if (alert.callout) textParts.push([alert.callout.title, alert.callout.body].filter(Boolean).join("\n"));
    if (actionLinkLabel && actionLinkUrl) textParts.push(`${actionLinkLabel}: ${actionLinkUrl}`);
    const text = textParts.join("\n\n");

    for (const recipient of recipients) {
      if (optedOut.has(recipient.userId)) {
        result.emailSkippedCount += 1;
        continue;
      }
      try {
        const sent = await sendTransactionalEmail({ to: recipient.email, subject: alert.subject, text, html });
        if (sent.sent) result.emailSentCount += 1;
        else result.emailFailedCount += 1;
      } catch {
        result.emailFailedCount += 1;
      }
    }
    return result;
  } catch (error) {
    return { ...result, error: error instanceof Error ? error.message : String(error) };
  }
}
