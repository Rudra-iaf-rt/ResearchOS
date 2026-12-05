import type { Person, ResearchDatabase, UserProfile } from "@/types";

/**
 * Workspace people directory.
 *
 * Derived from records that already reference real actors so pages and forms
 * never import seeded person arrays. Persistence-free and safe for a future
 * server-side projection.
 */

export function userToPerson(user: UserProfile): Person {
  return {
    id: user.id,
    name: user.name,
    initials: user.initials,
    role: user.role,
    color: user.avatarColor,
  };
}

export function buildPersonDirectory(db: ResearchDatabase): Map<string, Person> {
  const directory = new Map<string, Person>();
  const add = (person: Person | null | undefined) => {
    if (person && !directory.has(person.id)) directory.set(person.id, person);
  };

  add(userToPerson(db.user));
  db.projects.forEach((project) => {
    add(project.owner);
    project.members.forEach(add);
  });
  db.tasks.forEach((task) => add(task.assignee));
  db.activity.forEach((event) => add(event.actor));

  return directory;
}
