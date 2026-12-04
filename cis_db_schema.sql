--
-- PostgreSQL database dump
--

\restrict nBmulf67te8X6PJVRbuBcU84bRtQhCGt9RG9tbRUx8bLq9fGTviNPlnYB0uqlfl

-- Dumped from database version 18.7 (Homebrew)
-- Dumped by pg_dump version 18.4

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: btree_gist; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;


--
-- Name: EXTENSION btree_gist; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION btree_gist IS 'support for indexing common datatypes in GiST';


--
-- Name: pgcrypto; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;


--
-- Name: EXTENSION pgcrypto; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pgcrypto IS 'cryptographic functions';


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: admission_locations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.admission_locations (
    admission_location_id uuid DEFAULT gen_random_uuid() NOT NULL,
    admission_id uuid NOT NULL,
    facility_code text,
    department_code text,
    room_code text,
    bed_code text,
    device_id uuid,
    device_mac_observed text,
    start_at timestamp with time zone NOT NULL,
    end_at timestamp with time zone,
    source_system text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT admission_locations_check CHECK (((end_at IS NULL) OR (end_at > start_at)))
);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN admission_location_id SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN admission_id SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN facility_code SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN department_code SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN room_code SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN bed_code SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN device_id SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN device_mac_observed SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN start_at SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN end_at SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN source_system SET (pg_attver=30717368);
ALTER TABLE ONLY public.admission_locations ALTER COLUMN created_at SET (pg_attver=30717368);


--
-- Name: admissions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.admissions (
    admission_id uuid DEFAULT gen_random_uuid() NOT NULL,
    patient_id uuid NOT NULL,
    external_visit_id text,
    status text DEFAULT 'active'::text NOT NULL,
    admitted_at timestamp with time zone NOT NULL,
    discharged_at timestamp with time zone,
    source_system text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    facility_code text,
    CONSTRAINT admissions_check CHECK (((discharged_at IS NULL) OR (discharged_at >= admitted_at))),
    CONSTRAINT admissions_status_check CHECK ((status = ANY (ARRAY['active'::text, 'discharged'::text, 'cancelled'::text])))
);
ALTER TABLE ONLY public.admissions ALTER COLUMN admission_id SET (pg_attver=30650864);
ALTER TABLE ONLY public.admissions ALTER COLUMN patient_id SET (pg_attver=30650864);
ALTER TABLE ONLY public.admissions ALTER COLUMN external_visit_id SET (pg_attver=30650864);
ALTER TABLE ONLY public.admissions ALTER COLUMN status SET (pg_attver=30650864);
ALTER TABLE ONLY public.admissions ALTER COLUMN admitted_at SET (pg_attver=30650864);
ALTER TABLE ONLY public.admissions ALTER COLUMN discharged_at SET (pg_attver=30650864);
ALTER TABLE ONLY public.admissions ALTER COLUMN source_system SET (pg_attver=30650864);
ALTER TABLE ONLY public.admissions ALTER COLUMN created_at SET (pg_attver=30650864);
ALTER TABLE ONLY public.admissions ALTER COLUMN updated_at SET (pg_attver=30650864);
ALTER TABLE ONLY public.admissions ALTER COLUMN facility_code SET (pg_attver=35720992);


--
-- Name: adt_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.adt_events (
    adt_event_id uuid DEFAULT gen_random_uuid() NOT NULL,
    event_id text NOT NULL,
    event_type text NOT NULL,
    source_system text NOT NULL,
    facility_code text NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    payload jsonb NOT NULL,
    payload_hash text NOT NULL,
    patient_id uuid,
    admission_id uuid,
    processing_status text DEFAULT 'received'::text NOT NULL,
    processed_at timestamp with time zone,
    error_detail text,
    CONSTRAINT adt_events_status_check CHECK ((processing_status = ANY (ARRAY['received'::text, 'processing'::text, 'processed'::text, 'failed'::text, 'needs_reconciliation'::text]))),
    CONSTRAINT adt_events_type_check CHECK ((event_type = ANY (ARRAY['ADMISSION'::text, 'TRANSFER'::text, 'DISCHARGE'::text, 'PATIENT_UPDATE'::text])))
);
ALTER TABLE ONLY public.adt_events ALTER COLUMN adt_event_id SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN event_id SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN event_type SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN source_system SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN facility_code SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN occurred_at SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN received_at SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN payload SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN payload_hash SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN patient_id SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN admission_id SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN processing_status SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN processed_at SET (pg_attver=35802816);
ALTER TABLE ONLY public.adt_events ALTER COLUMN error_detail SET (pg_attver=35802816);


--
-- Name: devices; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.devices (
    device_id uuid DEFAULT gen_random_uuid() NOT NULL,
    device_identifier text,
    device_name text,
    mac_address text,
    manufacturer text,
    model text,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);
ALTER TABLE ONLY public.devices ALTER COLUMN device_id SET (pg_attver=30692072);
ALTER TABLE ONLY public.devices ALTER COLUMN device_identifier SET (pg_attver=30692072);
ALTER TABLE ONLY public.devices ALTER COLUMN device_name SET (pg_attver=30692072);
ALTER TABLE ONLY public.devices ALTER COLUMN mac_address SET (pg_attver=30692072);
ALTER TABLE ONLY public.devices ALTER COLUMN manufacturer SET (pg_attver=30692072);
ALTER TABLE ONLY public.devices ALTER COLUMN model SET (pg_attver=30692072);
ALTER TABLE ONLY public.devices ALTER COLUMN is_active SET (pg_attver=30692072);
ALTER TABLE ONLY public.devices ALTER COLUMN created_at SET (pg_attver=30692072);
ALTER TABLE ONLY public.devices ALTER COLUMN updated_at SET (pg_attver=30692072);


--
-- Name: integration_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.integration_messages (
    integration_message_id uuid DEFAULT gen_random_uuid() NOT NULL,
    direction text NOT NULL,
    source_system text,
    destination_system text,
    message_type text,
    message_control_id text,
    sending_application text,
    sending_facility text,
    receiving_application text,
    receiving_facility text,
    message_timestamp timestamp with time zone,
    raw_message text NOT NULL,
    processing_status text DEFAULT 'received'::text NOT NULL,
    ack_code text,
    ack_message text,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    processed_at timestamp with time zone,
    error_detail text,
    CONSTRAINT integration_messages_direction_check CHECK ((direction = ANY (ARRAY['inbound'::text, 'outbound'::text]))),
    CONSTRAINT integration_messages_processing_status_check CHECK ((processing_status = ANY (ARRAY['received'::text, 'processing'::text, 'processed'::text, 'failed'::text, 'needs_reconciliation'::text])))
);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN integration_message_id SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN direction SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN source_system SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN destination_system SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN message_type SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN message_control_id SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN sending_application SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN sending_facility SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN receiving_application SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN receiving_facility SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN message_timestamp SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN raw_message SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN processing_status SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN ack_code SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN ack_message SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN received_at SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN processed_at SET (pg_attver=30765624);
ALTER TABLE ONLY public.integration_messages ALTER COLUMN error_detail SET (pg_attver=30765624);


--
-- Name: integration_outbox; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.integration_outbox (
    outbox_id uuid DEFAULT gen_random_uuid() NOT NULL,
    destination_system text NOT NULL,
    message_type text NOT NULL,
    message_control_id text,
    payload text,
    status text DEFAULT 'pending'::text NOT NULL,
    attempt_count integer DEFAULT 0 NOT NULL,
    next_attempt_at timestamp with time zone DEFAULT now() NOT NULL,
    last_attempt_at timestamp with time zone,
    acknowledged_at timestamp with time zone,
    last_error text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    adt_event_id uuid,
    admission_id uuid,
    event_snapshot jsonb,
    ack_code text,
    ack_message text,
    sent_at timestamp with time zone,
    CONSTRAINT integration_outbox_content_check CHECK (((payload IS NOT NULL) OR (event_snapshot IS NOT NULL))),
    CONSTRAINT integration_outbox_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'sending'::text, 'sent'::text, 'acknowledged'::text, 'retry'::text, 'failed'::text, 'needs_reconciliation'::text])))
);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN outbox_id SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN destination_system SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN message_type SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN message_control_id SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN payload SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN status SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN attempt_count SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN next_attempt_at SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN last_attempt_at SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN acknowledged_at SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN last_error SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN created_at SET (pg_attver=30909088);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN adt_event_id SET (pg_attver=35975912);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN admission_id SET (pg_attver=35982624);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN event_snapshot SET (pg_attver=35983064);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN ack_code SET (pg_attver=35983504);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN ack_message SET (pg_attver=35983936);
ALTER TABLE ONLY public.integration_outbox ALTER COLUMN sent_at SET (pg_attver=35984368);


--
-- Name: observation_groups; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.observation_groups (
    observation_group_id uuid DEFAULT gen_random_uuid() NOT NULL,
    integration_message_id uuid NOT NULL,
    group_index integer NOT NULL,
    placer_order_number text,
    filler_order_number text,
    observation_code text,
    observation_text text,
    coding_system text,
    group_observed_at timestamp with time zone,
    resolved_patient_id uuid,
    resolved_admission_id uuid,
    admission_id uuid,
    match_status text DEFAULT 'pending'::text NOT NULL,
    match_method text,
    match_conflict text,
    match_details jsonb DEFAULT '{}'::jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    resolved_admission_location_id uuid,
    CONSTRAINT observation_groups_match_method_check CHECK (((match_method IS NULL) OR (match_method = ANY (ARRAY['patient_and_encounter'::text, 'patient_and_location'::text, 'location_only'::text, 'manual'::text, 'unmatched'::text])))),
    CONSTRAINT observation_groups_match_status_check CHECK ((match_status = ANY (ARRAY['pending'::text, 'matched'::text, 'unmatched'::text, 'ambiguous'::text, 'conflict'::text])))
);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN observation_group_id SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN integration_message_id SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN group_index SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN placer_order_number SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN filler_order_number SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN observation_code SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN observation_text SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN coding_system SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN group_observed_at SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN resolved_patient_id SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN resolved_admission_id SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN admission_id SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN match_status SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN match_method SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN match_conflict SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN match_details SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN created_at SET (pg_attver=30804360);
ALTER TABLE ONLY public.observation_groups ALTER COLUMN resolved_admission_location_id SET (pg_attver=32884496);


--
-- Name: observations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.observations (
    observation_id bigint NOT NULL,
    observation_group_id uuid NOT NULL,
    obx_set_id text,
    observation_code text,
    observation_text text,
    coding_system text,
    sub_id text,
    value_type text,
    value_raw text,
    value_numeric numeric,
    units_code text,
    units_text text,
    reference_range text,
    abnormal_flags text,
    result_status text,
    observed_at timestamp with time zone,
    equipment_instance_id text,
    observation_site text,
    raw_obx_segment text,
    received_at timestamp with time zone DEFAULT now() NOT NULL,
    resolved_admission_location_id uuid
);
ALTER TABLE ONLY public.observations ALTER COLUMN observation_id SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN observation_group_id SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN obx_set_id SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN observation_code SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN observation_text SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN coding_system SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN sub_id SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN value_type SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN value_raw SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN value_numeric SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN units_code SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN units_text SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN reference_range SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN abnormal_flags SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN result_status SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN observed_at SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN equipment_instance_id SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN observation_site SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN raw_obx_segment SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN received_at SET (pg_attver=30868704);
ALTER TABLE ONLY public.observations ALTER COLUMN resolved_admission_location_id SET (pg_attver=33359792);


--
-- Name: observations_observation_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.observations_observation_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: observations_observation_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.observations_observation_id_seq OWNED BY public.observations.observation_id;


--
-- Name: patient_identifiers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.patient_identifiers (
    patient_identifier_id uuid DEFAULT gen_random_uuid() NOT NULL,
    patient_id uuid NOT NULL,
    identifier_value text NOT NULL,
    assigning_authority text,
    identifier_type text,
    is_primary boolean DEFAULT false NOT NULL,
    valid_from timestamp with time zone,
    valid_to timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT patient_identifiers_check CHECK (((valid_to IS NULL) OR (valid_from IS NULL) OR (valid_to > valid_from)))
);
ALTER TABLE ONLY public.patient_identifiers ALTER COLUMN patient_identifier_id SET (pg_attver=30615648);
ALTER TABLE ONLY public.patient_identifiers ALTER COLUMN patient_id SET (pg_attver=30615648);
ALTER TABLE ONLY public.patient_identifiers ALTER COLUMN identifier_value SET (pg_attver=30615648);
ALTER TABLE ONLY public.patient_identifiers ALTER COLUMN assigning_authority SET (pg_attver=30615648);
ALTER TABLE ONLY public.patient_identifiers ALTER COLUMN identifier_type SET (pg_attver=30615648);
ALTER TABLE ONLY public.patient_identifiers ALTER COLUMN is_primary SET (pg_attver=30615648);
ALTER TABLE ONLY public.patient_identifiers ALTER COLUMN valid_from SET (pg_attver=30615648);
ALTER TABLE ONLY public.patient_identifiers ALTER COLUMN valid_to SET (pg_attver=30615648);
ALTER TABLE ONLY public.patient_identifiers ALTER COLUMN created_at SET (pg_attver=30615648);


--
-- Name: patients; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.patients (
    patient_id uuid DEFAULT gen_random_uuid() NOT NULL,
    display_name text,
    date_of_birth date,
    administrative_sex text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);
ALTER TABLE ONLY public.patients ALTER COLUMN patient_id SET (pg_attver=30594824);
ALTER TABLE ONLY public.patients ALTER COLUMN display_name SET (pg_attver=30594824);
ALTER TABLE ONLY public.patients ALTER COLUMN date_of_birth SET (pg_attver=30594824);
ALTER TABLE ONLY public.patients ALTER COLUMN administrative_sex SET (pg_attver=30594824);
ALTER TABLE ONLY public.patients ALTER COLUMN created_at SET (pg_attver=30594824);
ALTER TABLE ONLY public.patients ALTER COLUMN updated_at SET (pg_attver=30594824);


--
-- Name: observations observation_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observations ALTER COLUMN observation_id SET DEFAULT nextval('public.observations_observation_id_seq'::regclass);


--
-- Name: admission_locations admission_locations_admission_id_tstzrange_excl; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admission_locations
    ADD CONSTRAINT admission_locations_admission_id_tstzrange_excl EXCLUDE USING gist (admission_id WITH =, tstzrange(start_at, COALESCE(end_at, 'infinity'::timestamp with time zone), '[)'::text) WITH &&);


--
-- Name: admission_locations admission_locations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admission_locations
    ADD CONSTRAINT admission_locations_pkey PRIMARY KEY (admission_location_id);


--
-- Name: admissions admissions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admissions
    ADD CONSTRAINT admissions_pkey PRIMARY KEY (admission_id);


--
-- Name: adt_events adt_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.adt_events
    ADD CONSTRAINT adt_events_pkey PRIMARY KEY (adt_event_id);


--
-- Name: devices devices_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.devices
    ADD CONSTRAINT devices_pkey PRIMARY KEY (device_id);


--
-- Name: integration_messages integration_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.integration_messages
    ADD CONSTRAINT integration_messages_pkey PRIMARY KEY (integration_message_id);


--
-- Name: integration_outbox integration_outbox_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.integration_outbox
    ADD CONSTRAINT integration_outbox_pkey PRIMARY KEY (outbox_id);


--
-- Name: observation_groups observation_groups_integration_message_id_group_index_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observation_groups
    ADD CONSTRAINT observation_groups_integration_message_id_group_index_key UNIQUE (integration_message_id, group_index);


--
-- Name: observation_groups observation_groups_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observation_groups
    ADD CONSTRAINT observation_groups_pkey PRIMARY KEY (observation_group_id);


--
-- Name: observations observations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observations
    ADD CONSTRAINT observations_pkey PRIMARY KEY (observation_id);


--
-- Name: patient_identifiers patient_identifiers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.patient_identifiers
    ADD CONSTRAINT patient_identifiers_pkey PRIMARY KEY (patient_identifier_id);


--
-- Name: patients patients_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.patients
    ADD CONSTRAINT patients_pkey PRIMARY KEY (patient_id);


--
-- Name: adt_events uq_adt_events_source_event; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.adt_events
    ADD CONSTRAINT uq_adt_events_source_event UNIQUE (source_system, facility_code, event_id);


--
-- Name: idx_admission_locations_device_mac; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_admission_locations_device_mac ON public.admission_locations USING btree (device_mac_observed) WHERE (device_mac_observed IS NOT NULL);


--
-- Name: idx_admission_locations_location; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_admission_locations_location ON public.admission_locations USING btree (facility_code, department_code, room_code, bed_code, start_at, end_at);


--
-- Name: idx_admission_locations_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_admission_locations_time ON public.admission_locations USING btree (admission_id, start_at, end_at);


--
-- Name: idx_admissions_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_admissions_active ON public.admissions USING btree (status, admitted_at) WHERE (status = 'active'::text);


--
-- Name: idx_admissions_external_visit; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_admissions_external_visit ON public.admissions USING btree (external_visit_id) WHERE (external_visit_id IS NOT NULL);


--
-- Name: idx_admissions_patient_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_admissions_patient_time ON public.admissions USING btree (patient_id, admitted_at DESC);


--
-- Name: idx_adt_events_admission; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_adt_events_admission ON public.adt_events USING btree (admission_id, occurred_at);


--
-- Name: idx_adt_events_patient; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_adt_events_patient ON public.adt_events USING btree (patient_id);


--
-- Name: idx_adt_events_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_adt_events_status ON public.adt_events USING btree (processing_status, received_at);


--
-- Name: idx_devices_mac_address; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_devices_mac_address ON public.devices USING btree (mac_address) WHERE (mac_address IS NOT NULL);


--
-- Name: idx_integration_messages_control_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_integration_messages_control_id ON public.integration_messages USING btree (source_system, sending_application, sending_facility, message_control_id) WHERE (message_control_id IS NOT NULL);


--
-- Name: idx_integration_messages_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_integration_messages_status ON public.integration_messages USING btree (processing_status, received_at);


--
-- Name: idx_integration_outbox_pending; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_integration_outbox_pending ON public.integration_outbox USING btree (status, next_attempt_at) WHERE (status = ANY (ARRAY['pending'::text, 'retry'::text]));


--
-- Name: idx_observation_groups_admission; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_observation_groups_admission ON public.observation_groups USING btree (admission_id, group_observed_at);


--
-- Name: idx_observation_groups_match_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_observation_groups_match_status ON public.observation_groups USING btree (match_status, created_at);


--
-- Name: idx_observation_groups_resolved_location; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_observation_groups_resolved_location ON public.observation_groups USING btree (resolved_admission_location_id);


--
-- Name: idx_observations_code_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_observations_code_time ON public.observations USING btree (observation_code, observed_at);


--
-- Name: idx_observations_group; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_observations_group ON public.observations USING btree (observation_group_id);


--
-- Name: idx_observations_observed_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_observations_observed_at ON public.observations USING btree (observed_at);


--
-- Name: idx_observations_resolved_location; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_observations_resolved_location ON public.observations USING btree (resolved_admission_location_id);


--
-- Name: idx_outbox_admission; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_outbox_admission ON public.integration_outbox USING btree (admission_id, created_at);


--
-- Name: idx_patient_identifiers_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_patient_identifiers_lookup ON public.patient_identifiers USING btree (identifier_value, assigning_authority, identifier_type);


--
-- Name: idx_patient_identifiers_patient; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_patient_identifiers_patient ON public.patient_identifiers USING btree (patient_id);


--
-- Name: uq_admissions_external_visit_scope; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_admissions_external_visit_scope ON public.admissions USING btree (source_system, facility_code, external_visit_id) WHERE ((source_system IS NOT NULL) AND (facility_code IS NOT NULL) AND (external_visit_id IS NOT NULL));


--
-- Name: uq_integration_messages_inbound_control; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_integration_messages_inbound_control ON public.integration_messages USING btree (sending_application, sending_facility, message_control_id) WHERE ((direction = 'inbound'::text) AND (sending_application IS NOT NULL) AND (sending_facility IS NOT NULL) AND (message_control_id IS NOT NULL));


--
-- Name: uq_outbox_adt_event; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_outbox_adt_event ON public.integration_outbox USING btree (adt_event_id, destination_system, message_type) WHERE (adt_event_id IS NOT NULL);


--
-- Name: uq_outbox_message_control; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_outbox_message_control ON public.integration_outbox USING btree (destination_system, message_control_id) WHERE (message_control_id IS NOT NULL);


--
-- Name: uq_patient_identifiers_identity; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_patient_identifiers_identity ON public.patient_identifiers USING btree (identifier_value, assigning_authority, identifier_type) WHERE ((assigning_authority IS NOT NULL) AND (identifier_type IS NOT NULL));


--
-- Name: admission_locations admission_locations_admission_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admission_locations
    ADD CONSTRAINT admission_locations_admission_id_fkey FOREIGN KEY (admission_id) REFERENCES public.admissions(admission_id);


--
-- Name: admission_locations admission_locations_device_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admission_locations
    ADD CONSTRAINT admission_locations_device_id_fkey FOREIGN KEY (device_id) REFERENCES public.devices(device_id);


--
-- Name: admissions admissions_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admissions
    ADD CONSTRAINT admissions_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(patient_id);


--
-- Name: adt_events adt_events_admission_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.adt_events
    ADD CONSTRAINT adt_events_admission_id_fkey FOREIGN KEY (admission_id) REFERENCES public.admissions(admission_id);


--
-- Name: adt_events adt_events_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.adt_events
    ADD CONSTRAINT adt_events_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(patient_id);


--
-- Name: integration_outbox integration_outbox_admission_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.integration_outbox
    ADD CONSTRAINT integration_outbox_admission_id_fkey FOREIGN KEY (admission_id) REFERENCES public.admissions(admission_id);


--
-- Name: integration_outbox integration_outbox_adt_event_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.integration_outbox
    ADD CONSTRAINT integration_outbox_adt_event_id_fkey FOREIGN KEY (adt_event_id) REFERENCES public.adt_events(adt_event_id);


--
-- Name: observation_groups observation_groups_admission_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observation_groups
    ADD CONSTRAINT observation_groups_admission_id_fkey FOREIGN KEY (admission_id) REFERENCES public.admissions(admission_id);


--
-- Name: observation_groups observation_groups_integration_message_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observation_groups
    ADD CONSTRAINT observation_groups_integration_message_id_fkey FOREIGN KEY (integration_message_id) REFERENCES public.integration_messages(integration_message_id);


--
-- Name: observation_groups observation_groups_resolved_admission_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observation_groups
    ADD CONSTRAINT observation_groups_resolved_admission_id_fkey FOREIGN KEY (resolved_admission_id) REFERENCES public.admissions(admission_id);


--
-- Name: observation_groups observation_groups_resolved_admission_location_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observation_groups
    ADD CONSTRAINT observation_groups_resolved_admission_location_id_fkey FOREIGN KEY (resolved_admission_location_id) REFERENCES public.admission_locations(admission_location_id);


--
-- Name: observation_groups observation_groups_resolved_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observation_groups
    ADD CONSTRAINT observation_groups_resolved_patient_id_fkey FOREIGN KEY (resolved_patient_id) REFERENCES public.patients(patient_id);


--
-- Name: observations observations_observation_group_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observations
    ADD CONSTRAINT observations_observation_group_id_fkey FOREIGN KEY (observation_group_id) REFERENCES public.observation_groups(observation_group_id);


--
-- Name: observations observations_resolved_admission_location_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.observations
    ADD CONSTRAINT observations_resolved_admission_location_id_fkey FOREIGN KEY (resolved_admission_location_id) REFERENCES public.admission_locations(admission_location_id);


--
-- Name: patient_identifiers patient_identifiers_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.patient_identifiers
    ADD CONSTRAINT patient_identifiers_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(patient_id);


--
-- PostgreSQL database dump complete
--

\unrestrict nBmulf67te8X6PJVRbuBcU84bRtQhCGt9RG9tbRUx8bLq9fGTviNPlnYB0uqlfl

