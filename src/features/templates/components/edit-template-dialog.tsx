import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { Loader2, Save } from "lucide-react";
import { toast } from "sonner";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Input, Textarea } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { queryKeys } from "@/lib/query-keys";
import type { ResearchTemplate } from "@/types";
import { templatesApi } from "../api";

const editTemplateSchema = z.object({
  name: z.string().trim().min(3, "Give the template a name of at least 3 characters."),
  description: z
    .string()
    .trim()
    .min(10, "Describe the template in at least 10 characters."),
});

type EditTemplateValues = z.infer<typeof editTemplateSchema>;

function defaults(template: ResearchTemplate | null): EditTemplateValues {
  return {
    name: template?.name ?? "",
    description: template?.description ?? "",
  };
}

export function EditTemplateDialog({
  open,
  onOpenChange,
  template,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  template: ResearchTemplate | null;
}) {
  const queryClient = useQueryClient();
  const form = useForm<EditTemplateValues>({
    resolver: zodResolver(editTemplateSchema),
    defaultValues: defaults(template),
  });

  useEffect(() => {
    if (open) form.reset(defaults(template));
  }, [open, template, form]);

  const mutation = useMutation({
    mutationFn: (values: EditTemplateValues) => {
      if (!template) throw new Error("No template selected");
      if (template.system) throw new Error("System templates are read-only.");
      return templatesApi.update(template.id, values);
    },
    onSuccess: (updated) => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.templates });
      toast.success("Template updated", {
        description: `“${updated.name}” has been saved.`,
      });
      onOpenChange(false);
    },
    onError: (error: Error) => {
      toast.error("Could not update the template", { description: error.message });
    },
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Edit template</DialogTitle>
          <DialogDescription>
            Update the name and description shown on the template card. The prefilled
            structure is unchanged.
          </DialogDescription>
        </DialogHeader>

        <Form {...form}>
          <form
            onSubmit={form.handleSubmit((values) => mutation.mutate(values))}
            className="space-y-4"
          >
            <FormField
              control={form.control}
              name="name"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Template name</FormLabel>
                  <FormControl>
                    <Input placeholder="e.g. Weekly analysis log" {...field} autoFocus />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="description"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Description</FormLabel>
                  <FormControl>
                    <Textarea rows={3} placeholder="What is this template for?" {...field} />
                  </FormControl>
                  <FormDescription>
                    This appears on the template card so the team knows when to use it.
                  </FormDescription>
                  <FormMessage />
                </FormItem>
              )}
            />

            <DialogFooter className="pt-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => onOpenChange(false)}
                disabled={mutation.isPending}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={mutation.isPending || !template}>
                {mutation.isPending ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <Save className="size-4" />
                )}
                Save changes
              </Button>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  );
}
