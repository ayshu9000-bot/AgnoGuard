import { useState } from 'react';
import { Alert, Button, Card, Form, Input, Modal, Popconfirm, Select, Skeleton, Space } from 'antd';
import { Plus, Trash2 } from 'lucide-react';
import { describeError } from '@/api/errors';
import { useCreateUser, useCurrentUser, useDeleteUser, useRole, useUpdateUser, useUsers } from '@/api/queries';
import { DataTable } from '@/components/antd/medium';
import { StatusTag } from '@/components/antd/small';
import { PageHeader } from '@/components/layout/PageHeader';
import type { AppUser, Role } from '@/types/domain';

const ROLES: { value: Role; label: string; hint: string }[] = [
  { value: 'admin', label: 'Admin', hint: 'Everything, plus users' },
  { value: 'tester', label: 'Tester', hint: 'Add products, run checks' },
  { value: 'viewer', label: 'Viewer', hint: 'Read only' },
];

export function UsersPage() {
  const role = useRole();
  const users = useUsers();
  const me = useCurrentUser().data?.data;
  const update = useUpdateUser();
  const remove = useDeleteUser();
  const [adding, setAdding] = useState(false);
  const [resetUser, setResetUser] = useState<AppUser | null>(null);

  if (role !== null && role !== 'admin') {
    return (
      <div className="mx-auto max-w-4xl p-6">
        <Alert type="info" message="Only admins can manage users." showIcon />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-5xl space-y-5 p-6">
      <PageHeader
        title="Users"
        actions={
          <Button type="primary" icon={<Plus className="h-4 w-4" />} onClick={() => setAdding(true)}>
            Add user
          </Button>
        }
      />

      {users.isPending ? (
        <Card>
          <Skeleton active paragraph={{ rows: 4 }} />
        </Card>
      ) : users.isError ? (
        <Alert
          type="error"
          message="Failed to load users"
          description={describeError(users.error).message}
          action={
            <Button size="small" onClick={() => void users.refetch()}>
              Retry
            </Button>
          }
          showIcon
        />
      ) : (
        <Card title={`${users.data.length} ${users.data.length === 1 ? 'user' : 'users'}`} size="small">
          {(update.error || remove.error) && (
            <Alert
              type="error"
              className="mb-3"
              message={describeError((update.error ?? remove.error)!).message}
              showIcon
            />
          )}
          <DataTable<AppUser>
            rowKey="id"
            dataSource={users.data}
            columns={[
              {
                title: 'User',
                key: 'user',
                render: (_, u) => (
                  <div>
                    <div className="font-medium">
                      {u.name} {me?.id === u.id && <span className="text-xs text-muted-foreground">(you)</span>}
                    </div>
                    <div className="text-xs text-muted-foreground">{u.email}</div>
                  </div>
                ),
              },
              {
                title: 'Status',
                dataIndex: 'active',
                render: (active: boolean) => <StatusTag status={active ? 'enabled' : 'disabled'} label={active ? 'Active' : 'Off'} />,
              },
              {
                title: 'Last Sign-in',
                dataIndex: 'lastLoginAt',
                render: (ts) => (
                  <span className="text-xs text-muted-foreground">
                    {ts ? new Date(ts).toLocaleString() : 'Never'}
                  </span>
                ),
              },
              {
                title: 'Role',
                dataIndex: 'role',
                render: (r: Role, u) => (
                  <Select
                    size="small"
                    value={r}
                    disabled={update.isPending}
                    onChange={(next) => update.mutate({ id: u.id, role: next })}
                    options={ROLES.map((opt) => ({ label: opt.label, value: opt.value }))}
                    style={{ width: 110 }}
                    aria-label={`Role of ${u.name}`}
                  />
                ),
              },
              {
                title: 'Actions',
                key: 'actions',
                render: (_, u) => (
                  <Space size="small">
                    <Button size="small" onClick={() => setResetUser(u)}>
                      New password
                    </Button>
                    {me?.id !== u.id && (
                      <>
                        <Button
                          size="small"
                          disabled={update.isPending}
                          onClick={() => update.mutate({ id: u.id, active: !u.active })}
                        >
                          {u.active ? 'Turn off' : 'Turn on'}
                        </Button>
                        <Popconfirm
                          title={`Delete ${u.name}?`}
                          description="They are signed out and cannot sign in again."
                          okText="Delete"
                          okButtonProps={{ danger: true }}
                          onConfirm={() => remove.mutate(u.id)}
                        >
                          <Button type="text" danger size="small" icon={<Trash2 className="h-3.5 w-3.5" />} aria-label={`Delete ${u.name}`} />
                        </Popconfirm>
                      </>
                    )}
                  </Space>
                ),
              },
            ]}
          />
        </Card>
      )}

      <AddUserModal open={adding} onOpenChange={setAdding} />
      {resetUser && <NewPasswordModal user={resetUser} open={!!resetUser} onOpenChange={(v) => !v && setResetUser(null)} />}
    </div>
  );
}

function AddUserModal({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const create = useCreateUser();
  const [form] = Form.useForm<{ name: string; email: string; role: Role; password: string }>();

  const close = () => {
    form.resetFields();
    create.reset();
    onOpenChange(false);
  };

  return (
    <Modal
      open={open}
      title="Add user"
      onCancel={close}
      onOk={() => form.submit()}
      okText="Add"
      confirmLoading={create.isPending}
      destroyOnClose
    >
      <Form
        form={form}
        layout="vertical"
        initialValues={{ role: 'tester' }}
        onFinish={(values) => {
          create.mutate(values, { onSuccess: close });
        }}
      >
        <Form.Item name="name" label="Name" rules={[{ required: true, message: 'Name is required' }]}>
          <Input autoFocus />
        </Form.Item>
        <Form.Item name="email" label="Email" rules={[{ required: true, type: 'email', message: 'Valid email required' }]}>
          <Input />
        </Form.Item>
        <Form.Item name="role" label="Role" rules={[{ required: true }]}>
          <Select options={ROLES.map((r) => ({ label: `${r.label} — ${r.hint}`, value: r.value }))} />
        </Form.Item>
        <Form.Item
          name="password"
          label="Password"
          extra="At least 10 characters."
          rules={[{ required: true, min: 10, message: 'At least 10 characters.' }]}
        >
          <Input.Password autoComplete="new-password" />
        </Form.Item>
        {create.isError && <Alert type="error" message={describeError(create.error).message} showIcon />}
      </Form>
    </Modal>
  );
}

function NewPasswordModal({ user, open, onOpenChange }: { user: AppUser; open: boolean; onOpenChange: (open: boolean) => void }) {
  const update = useUpdateUser();
  const [form] = Form.useForm<{ password: string }>();

  const close = () => {
    form.resetFields();
    update.reset();
    onOpenChange(false);
  };

  return (
    <Modal
      open={open}
      title={`New password for ${user.name}`}
      onCancel={close}
      onOk={() => form.submit()}
      okText="Save"
      confirmLoading={update.isPending}
      destroyOnClose
    >
      <Form
        form={form}
        layout="vertical"
        onFinish={(values) => {
          update.mutate({ id: user.id, password: values.password }, { onSuccess: close });
        }}
      >
        <Form.Item
          name="password"
          label="Password"
          extra="They are signed out everywhere. Minimum 10 characters."
          rules={[{ required: true, min: 10, message: 'At least 10 characters.' }]}
        >
          <Input.Password autoComplete="new-password" autoFocus />
        </Form.Item>
        {update.isError && <Alert type="error" message={describeError(update.error).message} showIcon />}
      </Form>
    </Modal>
  );
}
