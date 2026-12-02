import { CustomerShell } from "@/components/customer/shell";

export default function CustomerLayout({ children }: LayoutProps<"/">) {
  return <CustomerShell>{children}</CustomerShell>;
}
