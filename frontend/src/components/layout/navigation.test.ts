import { describe, expect, it } from 'vitest';
import { NAV_GROUPS, NAV_ITEMS } from './navigation';

describe('menu', () => {
  it('has only pages that work', () => {
    expect(NAV_ITEMS.map((i) => i.label)).toEqual(['Home', 'Products', 'Users', 'Settings']);
  });

  it('has no duplicate paths and every item belongs to a group', () => {
    const paths = NAV_ITEMS.map((i) => i.path);
    expect(new Set(paths).size).toBe(paths.length);
    const groups = new Set(NAV_GROUPS.map((g) => g.id));
    for (const item of NAV_ITEMS) expect(groups.has(item.group)).toBe(true);
  });

  it('shows Users to admins only', () => {
    expect(NAV_ITEMS.filter((i) => i.adminOnly).map((i) => i.label)).toEqual(['Users']);
  });
});
