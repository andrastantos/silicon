////////////////////////////////////////////////////////////////////////////////
// Top
////////////////////////////////////////////////////////////////////////////////
module Top (
	input logic clk,
	input logic rst,
	input logic [9:0] paddr,
	input logic psel,
	input logic penable,
	output logic [31:0] prdata,
	input logic [31:0] pwdata,
	input logic pwrite,
	output logic pready
);

	logic [9:0] bus_1_paddr;
	logic bus_1_psel;
	logic bus_1_penable;
	logic [31:0] bus_1_pwdata;
	logic bus_1_pwrite;
	logic [31:0] bus_1_prdata;
	logic [31:0] reg0;
	logic bus_1_pready;

	always_ff @(posedge clk) bus_1_prdata <= rst ? 32'h0 : (1'h1 ? reg0 : 32'b0) ;
	always_ff @(posedge clk) reg0 <= rst ? 32'h0 : paddr[9:0] == 11'h400 & psel & penable & pwrite & bus_1_pready & 1'h1 ? pwdata[31:0] : reg0;
	assign bus_1_pready = 1'h1;

	assign bus_1_paddr = paddr;
	assign bus_1_psel = psel;
	assign bus_1_penable = penable;
	assign bus_1_pwdata = pwdata;
	assign bus_1_pwrite = pwrite;
	assign prdata = bus_1_prdata;
	assign pready = bus_1_pready;
endmodule


