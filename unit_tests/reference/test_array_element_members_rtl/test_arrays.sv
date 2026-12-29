////////////////////////////////////////////////////////////////////////////////
// top
////////////////////////////////////////////////////////////////////////////////
module top (
	output logic reqs_element_0_ready,
	input logic reqs_element_0_valid,
	input logic [3:0] reqs_element_0_data,
	output logic reqs_element_1_ready,
	input logic reqs_element_1_valid,
	input logic [3:0] reqs_element_1_data,

	input logic rsp_ready,
	output logic rsp_valid,
	output logic [3:0] rsp_data
);

	assign rsp_valid = reqs_element_0_valid | reqs_element_1_valid;
	assign rsp_data = reqs_element_0_valid ? reqs_element_0_data : reqs_element_1_data;
	assign reqs_element_1_ready = rsp_ready &  ~ reqs_element_0_valid;
	assign reqs_element_0_ready = rsp_ready;

endmodule


