import { transport } from "@/services/transport";
import {
  assertActiveWorkspaceRecord,
  isActiveWorkspaceRecord,
  mutateAuthorized,
} from "@/features/collaboration/access";

export const notificationsApi = {
  list: () =>
    transport.read((db) =>
      db.notifications
        .filter((notification) => isActiveWorkspaceRecord(db, notification))
        .sort((a, b) => b.createdAt.localeCompare(a.createdAt)),
    ),

  markRead: (id: string) =>
    mutateAuthorized("artifact:read", (db) => {
      const notification = db.notifications.find((item) => item.id === id);
      if (notification) {
        assertActiveWorkspaceRecord(db, notification);
        notification.read = true;
        notification.updatedBy = db.user.id;
      }
      return db.notifications;
    }),

  markAllRead: () =>
    mutateAuthorized("artifact:read", (db) => {
      db.notifications.forEach((notification) => {
        if (isActiveWorkspaceRecord(db, notification)) {
          notification.read = true;
          notification.updatedBy = db.user.id;
        }
      });
      return db.notifications;
    }),

  unreadCount: () =>
    transport.read(
      (db) =>
        db.notifications.filter(
          (notification) =>
            isActiveWorkspaceRecord(db, notification) && !notification.read,
        ).length,
    ),
};
