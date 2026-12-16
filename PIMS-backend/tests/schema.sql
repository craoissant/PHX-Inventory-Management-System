CREATE TABLE teams (
team_id uuid DEFAULT gen_random_uuid() NOT NULL,
team_code text NOT NULL,
team_name text NOT NULL,
active boolean DEFAULT true NOT NULL,
created_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE people (
person_id uuid DEFAULT gen_random_uuid() NOT NULL,
auth_user_id uuid,
first_name text NOT NULL,
last_name text NOT NULL,
email text NOT NULL,
phone text,
team_id uuid NOT NULL,
active boolean DEFAULT true NOT NULL,
created_at timestamp with time zone DEFAULT now() NOT NULL,
updated_at timestamp with time zone DEFAULT now() NOT NULL,
system_role text DEFAULT 'USER'::text NOT NULL
);
CREATE TABLE kits (
kit_id uuid DEFAULT gen_random_uuid() NOT NULL,
kit_code text NOT NULL,
kit_name text NOT NULL,
team_id uuid NOT NULL,
assigned_person_id uuid,
is_general boolean DEFAULT false NOT NULL,
active boolean DEFAULT true NOT NULL,
created_at timestamp with time zone DEFAULT now() NOT NULL,
updated_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE assets (
asset_id uuid DEFAULT gen_random_uuid() NOT NULL,
asset_code text NOT NULL,
name text NOT NULL,
make text,
model text,
asset_type text NOT NULL,
serial_number text,
team_id uuid NOT NULL,
kit_id uuid NOT NULL,
responsible_person_id uuid,
current_possession_id uuid,
status text DEFAULT 'AVAILABLE'::text NOT NULL,
notes text,
created_at timestamp with time zone DEFAULT now() NOT NULL,
updated_at timestamp with time zone DEFAULT now() NOT NULL
);
CREATE TABLE requests (
request_id uuid DEFAULT gen_random_uuid() NOT NULL,
requested_by uuid NOT NULL,
status text DEFAULT 'PENDING'::text NOT NULL,
purpose text,
needed_from timestamp with time zone,
needed_until timestamp with time zone,
decided_by uuid,
decided_at timestamp with time zone,
decision_notes text,
created_at timestamp with time zone DEFAULT now() NOT NULL,
updated_at timestamp with time zone DEFAULT now() NOT NULL,
request_type text DEFAULT 'ASSETS'::text NOT NULL,
requested_kit_id uuid
);
CREATE TABLE request_items (
request_item_id uuid DEFAULT gen_random_uuid() NOT NULL,
request_id uuid NOT NULL,
asset_id uuid NOT NULL,
notes text,
created_at timestamp with time zone DEFAULT now() NOT NULL,
item_status text DEFAULT 'REQUESTED'::text NOT NULL,
taken_at timestamp with time zone,
taken_verified_by uuid,
taken_verified_at timestamp with time zone,
returned_at timestamp with time zone,
return_verified_by uuid,
return_verified_at timestamp with time zone,
approval_status text DEFAULT 'PENDING'::text NOT NULL,
approved_by uuid,
approved_at timestamp with time zone,
decision_notes text
);
CREATE TABLE asset_movements (
movement_id uuid DEFAULT gen_random_uuid() NOT NULL,
asset_id uuid NOT NULL,
movement_type text NOT NULL,
from_kit_id uuid,
to_kit_id uuid,
from_responsible_person_id uuid,
to_responsible_person_id uuid,
from_possession_id uuid,
to_possession_id uuid,
from_status text,
to_status text,
reason text,
performed_by uuid,
notes text,
created_at timestamp with time zone DEFAULT now() NOT NULL
);
ALTER TABLE teams ADD CONSTRAINT teams_pkey PRIMARY KEY (team_id);
ALTER TABLE teams ADD CONSTRAINT teams_team_code_key UNIQUE (team_code);
ALTER TABLE teams ADD CONSTRAINT teams_team_name_key UNIQUE (team_name);
ALTER TABLE people ADD CONSTRAINT people_pkey PRIMARY KEY (person_id);
ALTER TABLE people ADD CONSTRAINT people_auth_user_id_key UNIQUE (auth_user_id);
ALTER TABLE people ADD CONSTRAINT people_email_key UNIQUE (email);
ALTER TABLE people ADD CONSTRAINT people_system_role_check CHECK ((system_role = ANY (ARRAY['USER'::text, 'MANAGER'::text, 'ADMIN'::text, 'DEVELOPER'::text])));
ALTER TABLE people ADD CONSTRAINT people_team_id_fkey FOREIGN KEY (team_id) REFERENCES teams(team_id);
ALTER TABLE kits ADD CONSTRAINT kits_pkey PRIMARY KEY (kit_id);
ALTER TABLE kits ADD CONSTRAINT kits_team_kit_code_unique UNIQUE (team_id, kit_code);
ALTER TABLE kits ADD CONSTRAINT kits_assigned_person_id_fkey FOREIGN KEY (assigned_person_id) REFERENCES people(person_id);
ALTER TABLE kits ADD CONSTRAINT kits_team_id_fkey FOREIGN KEY (team_id) REFERENCES teams(team_id);
ALTER TABLE assets ADD CONSTRAINT assets_pkey PRIMARY KEY (asset_id);
ALTER TABLE assets ADD CONSTRAINT assets_asset_code_key UNIQUE (asset_code);
ALTER TABLE assets ADD CONSTRAINT assets_status_check CHECK ((status = ANY (ARRAY['AVAILABLE'::text, 'CHECKED_OUT'::text, 'BORROWED'::text, 'IN_SERVICE'::text, 'DAMAGED'::text, 'MISSING'::text, 'LOST'::text, 'RETIRED'::text, 'REPAIR'::text])));
ALTER TABLE assets ADD CONSTRAINT assets_current_possession_id_fkey FOREIGN KEY (current_possession_id) REFERENCES people(person_id);
ALTER TABLE assets ADD CONSTRAINT assets_kit_id_fkey FOREIGN KEY (kit_id) REFERENCES kits(kit_id);
ALTER TABLE assets ADD CONSTRAINT assets_responsible_person_id_fkey FOREIGN KEY (responsible_person_id) REFERENCES people(person_id);
ALTER TABLE assets ADD CONSTRAINT assets_team_id_fkey FOREIGN KEY (team_id) REFERENCES teams(team_id);
ALTER TABLE requests ADD CONSTRAINT requests_pkey PRIMARY KEY (request_id);
ALTER TABLE requests ADD CONSTRAINT requests_check CHECK (((needed_until IS NULL) OR (needed_from IS NULL) OR (needed_until >= needed_from)));
ALTER TABLE requests ADD CONSTRAINT requests_request_type_check CHECK ((request_type = ANY (ARRAY['ASSETS'::text, 'KIT'::text])));
ALTER TABLE requests ADD CONSTRAINT requests_status_check CHECK ((status = ANY (ARRAY['PENDING'::text, 'APPROVED'::text, 'REJECTED'::text, 'CANCELLED'::text, 'FULFILLED'::text, 'CHECKOUT_PENDING'::text, 'CHECKED_OUT'::text, 'RETURN_PENDING'::text, 'COMPLETED'::text])));
ALTER TABLE requests ADD CONSTRAINT requests_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES people(person_id);
ALTER TABLE requests ADD CONSTRAINT requests_requested_kit_id_fkey FOREIGN KEY (requested_kit_id) REFERENCES kits(kit_id);
ALTER TABLE requests ADD CONSTRAINT requests_approved_by_fkey FOREIGN KEY (decided_by) REFERENCES people(person_id);
ALTER TABLE request_items ADD CONSTRAINT request_items_pkey PRIMARY KEY (request_item_id);
ALTER TABLE request_items ADD CONSTRAINT request_items_request_id_asset_id_key UNIQUE (request_id, asset_id);
ALTER TABLE request_items ADD CONSTRAINT request_items_approval_status_check CHECK ((approval_status = ANY (ARRAY['PENDING'::text, 'APPROVED'::text, 'REJECTED'::text])));
ALTER TABLE request_items ADD CONSTRAINT request_items_item_status_check CHECK ((item_status = ANY (ARRAY['REQUESTED'::text, 'TAKEN'::text, 'RETURNED'::text, 'VERIFIED'::text, 'MISSING'::text])));
ALTER TABLE request_items ADD CONSTRAINT request_items_asset_id_fkey FOREIGN KEY (asset_id) REFERENCES assets(asset_id);
ALTER TABLE request_items ADD CONSTRAINT request_items_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES people(person_id);
ALTER TABLE request_items ADD CONSTRAINT request_items_request_id_fkey FOREIGN KEY (request_id) REFERENCES requests(request_id) ON DELETE CASCADE;
ALTER TABLE request_items ADD CONSTRAINT request_items_return_verified_by_fkey FOREIGN KEY (return_verified_by) REFERENCES people(person_id);
ALTER TABLE request_items ADD CONSTRAINT request_items_taken_verified_by_fkey FOREIGN KEY (taken_verified_by) REFERENCES people(person_id);
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_pkey PRIMARY KEY (movement_id);
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_movement_type_check CHECK ((movement_type = ANY (ARRAY['ASSIGNMENT'::text, 'HANDOVER'::text, 'KIT_TRANSFER'::text, 'STATUS_CHANGE'::text, 'NOTE'::text])));
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_type_integrity_check CHECK ((((movement_type = 'HANDOVER'::text) AND (from_possession_id IS NOT NULL) AND (to_possession_id IS NOT NULL)) OR ((movement_type = 'KIT_TRANSFER'::text) AND (from_kit_id IS NOT NULL) AND (to_kit_id IS NOT NULL)) OR ((movement_type = 'STATUS_CHANGE'::text) AND (from_status IS NOT NULL) AND (to_status IS NOT NULL)) OR (movement_type = 'ASSIGNMENT'::text) OR (movement_type = 'NOTE'::text)));
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_from_responsible_person_id_fkey FOREIGN KEY (from_responsible_person_id) REFERENCES people(person_id);
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_asset_id_fkey FOREIGN KEY (asset_id) REFERENCES assets(asset_id);
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_to_kit_id_fkey FOREIGN KEY (to_kit_id) REFERENCES kits(kit_id);
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_to_possession_id_fkey FOREIGN KEY (to_possession_id) REFERENCES people(person_id);
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_to_responsible_person_id_fkey FOREIGN KEY (to_responsible_person_id) REFERENCES people(person_id);
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_performed_by_fkey FOREIGN KEY (performed_by) REFERENCES people(person_id);
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_from_kit_id_fkey FOREIGN KEY (from_kit_id) REFERENCES kits(kit_id);
ALTER TABLE asset_movements ADD CONSTRAINT asset_movements_from_possession_id_fkey FOREIGN KEY (from_possession_id) REFERENCES people(person_id);